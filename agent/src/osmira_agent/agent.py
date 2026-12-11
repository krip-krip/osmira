"""Main loop of the agent (ADR 0019): keeps each instance of this node running
with its latest configuration, routes the Core's events, reports the status.

- At start, use the local copy of the last configuration, so that the
  instances run even when the Core is unreachable.
- Listen to the Core's event stream (SSE): "config_changed" (and a "state"
  with another version) fetches the new configuration; "select" goes to the
  instance it names; "tally" and "umd" concern sources, so every instance
  gets them; "state" is split, each instance getting its selections. The
  stream is reopened after any break.
- Also ask the Core for a newer configuration every poll_interval_s, as a
  fallback (If-None-Match: a 304 costs almost nothing).
- Send the status every status_interval_s (the Core's heartbeat): node
  figures plus what each instance reports.
- Switches made locally (the gamepad) are sent to the Core; while it is
  unreachable they wait and are sent when it is back (the last command
  wins, ADR 0016). Meanwhile the Core's choice for that output is ignored.

The agent knows no module: instances are run through their adapter
(adapter.py, discovery.py) and supervised one by one (instances.py).
"""

import asyncio
import contextlib
import logging
import sys
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from osmira_agent import __version__, node_info
from osmira_agent.adapter import AdapterClass, Event, InstanceContext
from osmira_agent.core_client import CoreClient, CoreRefused, CoreUnavailable, CoreUnknownNode
from osmira_agent.instances import Instance
from osmira_agent.local_status import StatusFile, now_iso
from osmira_agent.metrics import SystemMetrics, throttled_flags
from osmira_agent.settings import Settings
from osmira_agent.store import NodeConfigStore, check_node_config

if TYPE_CHECKING:
    from osmira_agent.metrics_windows import WindowsMetrics

log = logging.getLogger(__name__)


class Agent:
    def __init__(
        self,
        settings: Settings,
        core: CoreClient,
        store: NodeConfigStore,
        adapters: Mapping[str, AdapterClass],
        hardware: dict[str, object] | None = None,
    ) -> None:
        self._settings = settings
        self._core = core
        self._store = store
        self._adapters = dict(adapters)
        self._hardware = hardware if hardware is not None else node_info.hardware()
        self._catalog = self._build_catalog()  # fixed for the life of the process
        self._metrics = _system_metrics()
        self._status_file = StatusFile(settings.state_dir)
        self._last_contact: str | None = None  # last status accepted by the Core
        self._refresh_lock = asyncio.Lock()
        self._report_now = asyncio.Event()
        self._status_error: str | None = None
        self._core_reachable: bool | None = None
        self._events_connected: bool | None = None
        self.config: dict[str, Any] | None = None  # node configuration
        self.instances: dict[str, Instance] = {}
        # Local switches not yet accepted by the Core: {(instance, output): source}.
        self._pending: dict[tuple[str, int], str] = {}
        self._pending_error: str | None = None
        # The Core knows this node (announced since the start, ADR 0023).
        self._announced = False
        self._announce_error: str | None = None

    @property
    def version(self) -> str | None:
        return self.config["version"] if self.config else None

    # --- start and configuration ----------------------------------------------

    async def start(self) -> None:
        stored = self._store.load()
        if stored is None:
            log.info("no local configuration yet: waiting for the Core")
        elif stored.get("node", {}).get("id") != self._settings.node_id:
            log.warning("local configuration belongs to another node: ignored")
        else:
            log.info("starting from the local configuration %s", stored["version"])
            await self._apply(stored)

    async def announce(self) -> bool:
        """Tell the Core who this node is, once per start and again when the
        Core no longer knows it (ADR 0023). True when the Core accepted it."""
        label = self._settings.label or node_info.hostname()
        try:
            created = await self._core.announce(label, node_info.hostname(), self._hardware)
        except (CoreUnavailable, CoreRefused) as exc:
            if str(exc) != self._announce_error:  # log each new problem once
                if isinstance(exc, CoreRefused):
                    log.error("%s: set another label in agent.toml and restart", exc)
                else:
                    log.warning("announce not delivered: %s", exc)
            self._announce_error = str(exc)
            return False
        self._announce_error = None
        self._announced = True
        log.info("%s by the Core as '%s'", "added" if created else "known", label)
        return True

    async def refresh(self) -> bool:
        """Ask the Core for a newer configuration. True if one was applied."""
        async with self._refresh_lock:  # polling and SSE may ask at the same time
            if not self._announced and not await self.announce():
                return False
            known = self.version
            try:
                data = await self._core.fetch_config(known)
            except CoreUnknownNode as exc:
                # Deleted in the Core meanwhile: announce again at the next poll.
                log.warning("%s; announcing again", exc)
                self._announced = False
                return False
            except CoreUnavailable as exc:
                if self._core_reachable is not False:  # log once per outage
                    log.warning("%s; keeping the current configuration", exc)
                self._core_reachable = False
                return False
            if self._core_reachable is False:
                log.info("Core reachable again")
            self._core_reachable = True
            if data is None or data["version"] == known:
                return False
            try:
                check_node_config(data)
            except ValueError as exc:
                log.error("configuration from the Core refused: %s", exc)
                return False
            log.info("new configuration %s from the Core", data["version"])
            self._store.save(data)
            await self._apply(data)
            return True

    async def _apply(self, data: dict[str, Any]) -> None:
        self.config = data
        wanted = {item["id"]: item for item in data["instances"]}
        for instance_id in list(self.instances):
            instance = self.instances[instance_id]
            item = wanted.get(instance_id)
            if item is None or item["module"] != instance.module:
                log.info("instance %s removed from this node", instance_id)
                await instance.stop()
                del self.instances[instance_id]
        for instance_id, item in wanted.items():
            instance = self.instances.get(instance_id)
            if instance is None:
                instance = self._new_instance(instance_id, item["module"])
                self.instances[instance_id] = instance
            if item["version"] != instance.version:
                await instance.apply(item["config"], item["version"])

    def _new_instance(self, instance_id: str, module: str) -> Instance:
        adapter_class = self._adapters.get(module)
        if adapter_class is None:
            log.warning(
                "instance %s: module %s has no adapter on this node, not started",
                instance_id,
                module,
            )
        context = InstanceContext(
            instance_id=instance_id,
            state_dir=self._settings.state_dir / instance_id,
            settings_dir=self._settings.settings_dir,
            report_now=self._report_now.set,
            send_selection=lambda output, source_id: self._send_selection(
                instance_id, output, source_id
            ),
        )
        return Instance(
            instance_id,
            module,
            adapter_class,
            context,
            self._settings.modules.get(module, {}),
            self._settings.restart_delay_s,
        )

    # --- events from the Core ---------------------------------------------------

    async def on_event(self, event: Event) -> None:
        if event.name == "config_changed":
            if event.data.get("version") != self.version:
                await self.refresh()
            return
        if event.name == "state" and event.data.get("config_version") != self.version:
            await self.refresh()
        for instance in self._targets(event):
            forwarded = self._without_pending(instance.id, self._for_instance(instance, event))
            if forwarded is not None:
                await instance.handle_event(forwarded)
        if event.name == "state":
            await self.send_pending()

    def _targets(self, event: Event) -> list[Instance]:
        named = event.data.get("instance")
        if isinstance(named, str):
            return [self.instances[named]] if named in self.instances else []
        return list(self.instances.values())

    @staticmethod
    def _for_instance(instance: Instance, event: Event) -> Event:
        """The node's "state" as one instance sees it: its configuration
        version, its selections, the sources' tally and UMD."""
        if event.name != "state":
            return event
        per_instance = event.data.get("instances")
        mine = per_instance.get(instance.id, {}) if isinstance(per_instance, dict) else {}
        data: dict[str, Any] = {
            "config_version": instance.version,
            "selections": mine.get("selections", []) if isinstance(mine, dict) else [],
        }
        if "sources" in event.data:
            data["sources"] = event.data["sources"]
        return Event("state", data)

    def _without_pending(self, instance_id: str, event: Event) -> Event | None:
        """Hide the Core's choice for outputs switched locally and not yet
        sent: the local switch is on its way to the Core."""
        pending = {output for (iid, output) in self._pending if iid == instance_id}
        if not pending:
            return event
        if event.name == "select" and event.data.get("output") in pending:
            return None
        if event.name == "state" and isinstance(event.data.get("selections"), list):
            selections = [
                item
                for item in event.data["selections"]
                if not (isinstance(item, dict) and item.get("output") in pending)
            ]
            return Event("state", {**event.data, "selections": selections})
        return event

    async def listen(self, stop: asyncio.Event) -> None:
        """Follow the event stream, reopening it after any break."""
        while not stop.is_set():
            if not self._announced:  # the Core does not know this node yet
                await _wait(stop, self._settings.events_retry_s)
                continue
            try:
                async for event in self._core.events():
                    if not self._events_connected:
                        log.info("event stream connected")
                        self._events_connected = True
                    await self.on_event(event)
                raise CoreUnavailable("event stream closed by the Core")
            except CoreUnavailable as exc:
                if self._events_connected is not False:  # log once per outage
                    log.warning("%s; retrying every %.0f s", exc, self._settings.events_retry_s)
                self._events_connected = False
            await _wait(stop, self._settings.events_retry_s)

    # --- switches made locally ----------------------------------------------------

    async def _send_selection(self, instance_id: str, output: int, source_id: str) -> None:
        self._pending[(instance_id, output)] = source_id
        await self.send_pending()

    async def send_pending(self) -> None:
        """Tell the Core the switches made locally (kept while unreachable)."""
        for key, source_id in list(self._pending.items()):
            instance_id, output = key
            try:
                await self._core.put_selection(instance_id, output, source_id)
            except CoreUnavailable as exc:
                if str(exc) != self._pending_error:  # log each new problem once
                    log.warning("switch to %s not sent to the Core yet: %s", source_id, exc)
                self._pending_error = str(exc)
                return
            except CoreRefused as exc:
                log.warning("%s", exc)  # the Core will send its own choice
            if self._pending.get(key) == source_id:  # no newer switch meanwhile
                del self._pending[key]
            self._pending_error = None

    # --- status report (heartbeat) ----------------------------------------------

    def _build_catalog(self) -> dict[str, Any]:
        """What this node can run: its adapters and what each one offers."""
        catalog: dict[str, Any] = {}
        for module, adapter_class in sorted(self._adapters.items()):
            try:
                catalog.update(adapter_class.catalog())
            except Exception:
                log.exception("catalog of module %s unavailable", module)
        catalog["adapters"] = {
            module: getattr(adapter_class, "version", "")
            for module, adapter_class in sorted(self._adapters.items())
        }
        return catalog

    def _watched_processes(self) -> dict[str, str]:
        watched: dict[str, str] = {}
        for instance in self.instances.values():
            adapter_class = self._adapters.get(instance.module)
            if adapter_class is not None:
                watched.update(getattr(adapter_class, "processes", {}))
        return watched

    async def status(self) -> dict[str, Any]:
        """What the Core shows about this node and its instances (docs/api.md)."""
        watched = self._watched_processes()
        metrics = await asyncio.to_thread(lambda: self._metrics.sample(throttled_flags(), watched))
        result: dict[str, Any] = {
            "metrics": metrics,
            "agent_version": __version__,
            "hostname": node_info.hostname(),
            "addresses": node_info.addresses(),
            "config_version": self.version,
            "hardware": self._hardware,
            "system": {"uptime_s": node_info.uptime_s(), "temp_c": node_info.temperature_c()},
            # Drivers, input types, gamepad models...: the Core keeps the last one.
            "catalog": self._catalog,
            "instances": [],
        }
        for instance in self.instances.values():
            part = await instance.status() or {}
            # Figures of the node seen by the instance (CMA, temperature...).
            system = part.pop("system", None)
            if isinstance(system, dict):
                result["system"].update(system)
            summary = instance.summary()
            summary["status"] = part
            result["instances"].append(summary)
        return result

    async def report(self, stop: asyncio.Event) -> None:
        """Send the status every status_interval_s (the Core's heartbeat), and
        right after an instance asks for it (a switch)."""
        while not stop.is_set():
            self._report_now.clear()
            status = await self.status()
            delivered = False
            if self._announced:  # otherwise the Core does not know this node yet
                try:
                    await self._core.post_status(status)
                except CoreUnavailable as exc:
                    if str(exc) != self._status_error:  # log each new problem once
                        log.warning("status not delivered: %s", exc)
                    self._status_error = str(exc)
                else:
                    self._status_error = None
                    self._last_contact = now_iso()
                    delivered = True
            # Also while the Core is away: that is when local tools need it.
            await asyncio.to_thread(self._status_file.write, status, delivered, self._last_contact)
            if self._announced:
                await self.send_pending()  # local switches made while the Core was away
            await _wait_either(stop, self._report_now, self._settings.status_interval_s)

    # --- main loop ----------------------------------------------------------------

    async def poll(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.refresh()
            await _wait(stop, self._settings.poll_interval_s)

    async def run(self, stop: asyncio.Event) -> None:
        await self.start()
        tasks = [
            asyncio.create_task(self.poll(stop), name="poll"),
            asyncio.create_task(self.listen(stop), name="events"),
            asyncio.create_task(self.report(stop), name="status"),
        ]
        await stop.wait()
        log.info("stopping")
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        # Each instance leaves a safe state (OsmiraCam stops its cameras first).
        for instance in self.instances.values():
            await instance.stop()


def _system_metrics() -> "SystemMetrics | WindowsMetrics":
    """/proc and /sys on Linux; psutil on Windows (ADR 0025)."""
    if sys.platform == "win32":
        from osmira_agent.metrics_windows import WindowsMetrics

        return WindowsMetrics()
    return SystemMetrics()


async def _wait(stop: asyncio.Event, seconds: float) -> None:
    """Sleep, but wake up at once when the agent stops."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


async def _wait_either(stop: asyncio.Event, wake: asyncio.Event, seconds: float) -> None:
    """Sleep `seconds`, but wake up at once when the agent stops or `wake` is set."""
    waiters = [asyncio.ensure_future(stop.wait()), asyncio.ensure_future(wake.wait())]
    try:
        await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for waiter in waiters:
            waiter.cancel()
