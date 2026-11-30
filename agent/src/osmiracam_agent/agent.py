"""Main loop: keep the player running with the latest station configuration and
show on each output the source chosen in the Core's matrix (ADR 0009).

- At start, use the local copies of the last configuration and selection, so
  the station shows pictures even when the Core is unreachable.
- Listen to the Core's event stream (SSE): "select" switches the player at once,
  "config_changed" fetches the new configuration. The stream is reopened
  after any break.
- Also ask the Core for a newer configuration every poll_interval_s, as a
  fallback (If-None-Match: a 304 costs almost nothing).
- A new configuration rewrites osmiracam-player.conf and restarts the player, which then
  starts each output on its selected source.
- Camera control (pilot.py): the source shown on the output followed by the
  gamepad is the one it drives. A switch made on the gamepad shows the new
  source at once, then is sent to the Core; if the Core is unreachable it
  waits and is sent when the Core is back (the last command wins, ADR 0016).
- Tally and UMD ("tally", "umd" events, and in "state"): pushed to the player on
  the source's input and written in osmiracam-player.conf (a restarted player shows
  them at once); checked against the player's /status at every status report.
  Kept in memory only: after a restart of the agent without the Core, tally
  off and the sources' labels, until the Core answers. While the Core is
  merely unreachable, the last tally stays.
"""

import asyncio
import contextlib
import logging
import os
from pathlib import Path
from typing import Any

from osmiracam_agent import __version__, player_conf, station_info
from osmiracam_agent.control.actions import SelectSource
from osmiracam_agent.control.catalog import build_catalog
from osmiracam_agent.core_client import CoreClient, CoreEvent, CoreRefused, CoreUnavailable
from osmiracam_agent.metrics import SystemMetrics, throttled_flags
from osmiracam_agent.pilot import Pilot
from osmiracam_agent.player_client import PlayerClient, PlayerUnavailable
from osmiracam_agent.player_conf import TALLY_VALUES, tally_of, umd_text
from osmiracam_agent.settings import MAX_OUTPUTS, Settings
from osmiracam_agent.station_config import (
    ConfigStore,
    SelectionStore,
    SlotsStore,
    Source,
    StationConfig,
)
from osmiracam_agent.supervisor import Supervisor

log = logging.getLogger(__name__)

SELECT_RETRY_INTERVAL_S = 0.5
LABEL_MAX_BYTES = 95  # the player cuts longer UMD texts


class Agent:
    def __init__(
        self,
        settings: Settings,
        core: CoreClient,
        store: ConfigStore,
        supervisor: Supervisor,
        player: PlayerClient,
        selection_store: SelectionStore,
        hardware: dict[str, object] | None = None,
        pilot: Pilot | None = None,
    ) -> None:
        self._settings = settings
        self._core = core
        self._store = store
        self._supervisor = supervisor
        self._player = player
        self._selection_store = selection_store
        self._hardware = hardware if hardware is not None else station_info.hardware()
        self._catalog = build_catalog()  # fixed for the life of the process
        self._status_error: str | None = None
        self._metrics = SystemMetrics()
        self._refresh_lock = asyncio.Lock()
        # Switch still waiting for the player, per output (the latest choice wins).
        self._select_tasks: dict[int, asyncio.Task[None]] = {}
        # Set after a switch: the status goes at once, so that the Core's
        # matrix sees the switch acknowledged (orange -> blue) without waiting.
        self._report_now = asyncio.Event()
        self._core_reachable: bool | None = None
        self._events_connected: bool | None = None
        self.config: StationConfig | None = None
        # Source chosen by the Core for each output (missing or None: no choice).
        self.selected: dict[int, str | None] = {}
        # Last player input successfully switched to, per output (logs, tests).
        self.shown_slots: dict[int, int] = {}
        # Source id in each player input (stable across configuration changes).
        self.assignment: list[str | None] | None = None
        self._slots_store = SlotsStore(settings.state_dir)
        # From the Core, per source id (missing: tally off, the source's label).
        self.tally: dict[str, str] = {}
        self.umd: dict[str, str] = {}
        self._pilot = pilot
        if pilot is not None:
            pilot.on_switch = self.gamepad_switch
            pilot.tally_of = lambda source_id: tally_of(source_id, self.tally)
        # Switches made on the gamepad not yet accepted by the Core, per output.
        self._pending: dict[int, str] = {}
        self._pending_error: str | None = None

    # --- start and configuration ----------------------------------------------

    async def start(self) -> None:
        self.selected = self._selection_store.load()
        self.assignment = self._slots_store.load()
        stored = self._store.load()
        if stored is None:
            log.info("no local configuration yet: waiting for the Core")
        elif stored["station"]["id"] != self._settings.station_id:
            log.warning("local configuration belongs to another station: ignored")
        else:
            log.info("starting from the local configuration %s", stored["version"])
            await self._apply(stored)

    async def refresh(self) -> bool:
        """Ask the Core for a newer configuration. True if one was applied."""
        async with self._refresh_lock:  # polling and SSE may ask at the same time
            known = self.config.version if self.config else None
            try:
                data = await self._core.fetch_config(known)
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
            log.info("new configuration %s from the Core", data["version"])
            self._store.save(data)
            await self._apply(data)
            return True

    async def _apply(self, data: dict[str, Any]) -> None:
        config = StationConfig.from_json(data)
        ptz = self._settings.player
        if len(config.sources) > ptz.slots:
            log.warning(
                "%d sources in the configuration, the player has %d inputs: only the first %d"
                " shown",
                len(config.sources),
                ptz.slots,
                ptz.slots,
            )
        tag = self._settings.tag_srt_streamid
        old_config, old_assignment = self.config, self.assignment
        assignment = player_conf.assign_slots(config, ptz.slots, old_assignment)
        text = player_conf.render(config, ptz, self.selected, tag, assignment, self.umd, self.tally)
        _write_atomic(ptz.conf_path, text)  # for the next start of the player
        self.config, self.assignment = config, assignment
        self._slots_store.save(assignment)
        if self._pilot is not None:
            await self._pilot.apply(config)
            await self._pilot.follow(self.shown_source(self._pilot.output))

        if not self._supervisor.running:
            self._supervisor.start()
            return
        if old_config is None or player_conf.restart_settings(
            old_config, ptz, old_assignment
        ) != player_conf.restart_settings(config, ptz, assignment):
            log.info("player settings changed: restarting it")
            await self._supervisor.restart()
            return
        # Only the inputs that changed, without disturbing the picture on screen.
        before = player_conf.slot_inputs(old_config, ptz.slots, old_assignment, tag, self.umd)
        after = player_conf.slot_inputs(config, ptz.slots, assignment, tag, self.umd)
        try:
            for slot, (old, new) in enumerate(zip(before, after, strict=True), start=1):
                if (new[0], new[2]) != (old[0], old[2]):
                    await self._player.set_input(slot, new[0], new[2])
                    log.info("input %d: %s (%d ms)", slot, new[0] or "disabled", new[2])
                if new[1] != old[1]:
                    await self._player.set_label(slot, new[1])
        except PlayerUnavailable as exc:
            log.warning("cannot update the player inputs live (%s): restarting it", exc)
            await self._supervisor.restart()
            return
        # A shown source may have left: show the sources chosen by the Core again.
        for output in range(1, player_conf.output_count(config) + 1):
            await self.select(self.selected.get(output), output)

    # --- selection --------------------------------------------------------------

    async def select(self, source_id: str | None, output: int = 1) -> None:
        """Show on `output` the source chosen by the Core (None: first viewable source)."""
        if source_id != self.selected.get(output):
            self.selected[output] = source_id
            self._selection_store.save(self.selected)
        if self.config is None:
            return  # applied as start_camera once a configuration arrives
        slots = self._settings.player.slots
        slot = player_conf.display_slot(self.config, slots, source_id, self.assignment)
        if source_id is not None and source_id not in (self.assignment or []):
            log.warning(
                "source '%s' is not among the player inputs: showing input %d", source_id, slot
            )
        if self._pilot is not None and output == self._pilot.output:
            await self._pilot.follow(self._slot_source_id(slot))
        # Latest choice wins: drop a switch of this output still waiting for the player.
        previous = self._select_tasks.get(output)
        if previous is not None:
            previous.cancel()
        self._select_tasks[output] = asyncio.create_task(
            self._push_select(slot, output), name=f"player-select-{output}"
        )

    async def _push_select(self, slot: int, output: int) -> None:
        """Switch the player, retrying while it is (re)starting."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.player.select_retry_s
        while True:
            try:
                await self._player.select(slot, output)
            except PlayerUnavailable as exc:
                if loop.time() >= deadline:
                    log.warning(
                        "could not switch the player output %d to input %d: %s", output, slot, exc
                    )
                    return
                await asyncio.sleep(SELECT_RETRY_INTERVAL_S)
            else:
                self.shown_slots[output] = slot
                self._report_now.set()
                log.info(
                    "output %d: showing input %d (%s)",
                    output,
                    slot,
                    self.selected.get(output) or "first viewable source",
                )
                return

    def shown_source(self, output: int) -> str | None:
        """Source shown on an output: the Core's choice, or the first viewable one."""
        if self.config is None:
            return None
        slots = self._settings.player.slots
        slot = player_conf.display_slot(
            self.config, slots, self.selected.get(output), self.assignment
        )
        return self._slot_source_id(slot)

    def _slot_source_id(self, slot: int) -> str | None:
        if self.config is None:
            return None
        sources = player_conf.slot_sources(
            self.config, self._settings.player.slots, self.assignment
        )
        return _slot_source(sources, slot)

    # --- switch from the gamepad ----------------------------------------------------

    async def gamepad_switch(self, action: SelectSource) -> None:
        """Previous / next / n-th viewable source (in position order, wrapping
        around) on the output the gamepad follows."""
        if self.config is None or self._pilot is None:
            return
        output = self._pilot.output
        viewable = [c.id for c in self.config.sources if c.view and c.id in (self.assignment or [])]
        if not viewable:
            return
        current = self.shown_source(output)
        index = viewable.index(current) if current in viewable else -1
        match action.target:
            case "next":
                source_id = viewable[(index + 1) % len(viewable)]
            case "previous":
                source_id = viewable[(index - 1) % len(viewable)] if index >= 0 else viewable[-1]
            case int(number) if 1 <= number <= len(viewable):
                source_id = viewable[number - 1]
            case _:
                log.info("gamepad asked source %s: no such source here", action.target)
                return
        if source_id == current:
            return
        log.info("gamepad: output %d -> %s", output, source_id)
        await self.select(source_id, output)
        self._pending[output] = source_id
        await self.send_pending()

    async def send_pending(self) -> None:
        """Tell the Core the switches made on the gamepad (kept while unreachable)."""
        for output, source_id in list(self._pending.items()):
            try:
                await self._core.put_selection(output, source_id)
            except CoreUnavailable as exc:
                if str(exc) != self._pending_error:  # log each new problem once
                    log.warning("switch to %s not sent to the Core yet: %s", source_id, exc)
                self._pending_error = str(exc)
                return
            except CoreRefused as exc:
                log.warning("%s", exc)  # the Core will send its own choice
            if self._pending.get(output) == source_id:  # no newer switch meanwhile
                del self._pending[output]
            self._pending_error = None

    def _known_output(self, output: object) -> bool:
        """An output of this station that the player has (others are ignored)."""
        if not isinstance(output, int):
            return False
        count = player_conf.output_count(self.config) if self.config else MAX_OUTPUTS
        return 1 <= output <= count

    # --- events from the Core ---------------------------------------------------

    async def on_event(self, event: CoreEvent) -> None:
        current = self.config.version if self.config else None
        if event.name == "state":
            # Taken before the refresh: a new osmiracam-player.conf then has them already.
            changed = self._take_states(event.data.get("sources"))
            if event.data.get("config_version") != current:
                await self.refresh()
            for item in event.data.get("selections", []):
                if item.get("output") in self._pending:
                    continue  # a newer switch made on the gamepad: the Core gets it now
                if self._known_output(item.get("output")):
                    await self.select(item.get("source_id"), item["output"])
            await self._show_states(changed)
            await self.send_pending()
        elif event.name == "select":
            if event.data.get("output") in self._pending:
                return  # our own switch is on its way to the Core
            if self._known_output(event.data.get("output")):
                await self.select(event.data.get("source_id"), event.data["output"])
        elif event.name == "config_changed":
            if event.data.get("version") != current:
                await self.refresh()
        elif event.name == "tally":
            source_id, value = event.data.get("source_id"), event.data.get("tally")
            if not isinstance(source_id, str) or value not in TALLY_VALUES:
                log.warning("tally event ignored: %s", event.data)
            elif tally_of(source_id, self.tally) != value:
                self.tally[source_id] = str(value)
                await self._show_states({source_id})
        elif event.name == "umd":
            source_id, text = event.data.get("source_id"), event.data.get("text")
            if not isinstance(source_id, str) or not isinstance(text, str):
                log.warning("umd event ignored: %s", event.data)
            elif self.umd.get(source_id) != text:
                self.umd[source_id] = text
                await self._show_states({source_id})
        else:
            log.debug("ignoring unknown event %s", event.name)

    # --- tally and UMD -----------------------------------------------------------

    def _take_states(self, items: object) -> set[str]:
        """Tally and UMD of every source from a "state" event; returns the
        sources whose tally or text changed. None (older Core): left as is."""
        if not isinstance(items, list):
            return set()
        tally: dict[str, str] = {}
        umd: dict[str, str] = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("source_id"), str):
                continue
            source_id = item["source_id"]
            if item.get("tally") in TALLY_VALUES:
                tally[source_id] = item["tally"]
            if isinstance(item.get("umd"), str):
                umd[source_id] = item["umd"]
        labels = {c.id: c.label for c in self.config.sources} if self.config else {}

        def shown(source_id: str, texts: dict[str, str]) -> str:
            return texts.get(source_id) or labels.get(source_id, "")

        changed = {
            c
            for c in self.tally.keys() | tally.keys() | self.umd.keys() | umd.keys()
            if tally_of(c, self.tally) != tally_of(c, tally) or shown(c, self.umd) != shown(c, umd)
        }
        self.tally, self.umd = tally, umd
        return changed

    async def _show_states(self, source_ids: set[str]) -> None:
        """Write osmiracam-player.conf, then push tally and UMD of these sources to
        the player. If the player does not answer (restarting), the conf file or the
        next check (status report) puts it right."""
        if not source_ids or self.config is None:
            return
        if self._pilot is not None:
            self._pilot.refresh_feedback()  # light bar at once
        ptz = self._settings.player
        text = player_conf.render(
            self.config,
            ptz,
            self.selected,
            self._settings.tag_srt_streamid,
            self.assignment,
            self.umd,
            self.tally,
        )
        _write_atomic(ptz.conf_path, text)
        for slot, source in enumerate(self._slot_sources(), start=1):
            if source is None or source.id not in source_ids:
                continue
            try:
                await self._player.set_tally(slot, tally_of(source.id, self.tally))
                await self._player.set_label(slot, umd_text(source, self.umd))
            except PlayerUnavailable as exc:
                log.debug("tally/UMD of %s not pushed yet: %s", source.id, exc)
                return
            log.info(
                "%s: tally %s, UMD %r",
                source.id,
                tally_of(source.id, self.tally),
                umd_text(source, self.umd),
            )

    async def _check_states(self, ptz_status: dict[str, Any]) -> None:
        """Put right what the player shows when it differs (it restarted, or a
        push was lost)."""
        sources = self._slot_sources()
        for entry in ptz_status.get("cameras", []):
            index = int(entry.get("cam", 0)) - 1
            source = sources[index] if 0 <= index < len(sources) else None
            if source is None:
                continue
            wanted_tally = tally_of(source.id, self.tally)
            wanted_label = umd_text(source, self.umd)
            try:
                if entry.get("tally") != wanted_tally:
                    await self._player.set_tally(index + 1, wanted_tally)
                if not _label_matches(str(entry.get("label", "")), wanted_label):
                    await self._player.set_label(index + 1, wanted_label)
            except PlayerUnavailable:
                return

    def _slot_sources(self) -> list[Source | None]:
        if self.config is None:
            return []
        return player_conf.slot_sources(self.config, self._settings.player.slots, self.assignment)

    async def listen(self, stop: asyncio.Event) -> None:
        """Follow the event stream, reopening it after any break."""
        while not stop.is_set():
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

    # --- status report (heartbeat) ----------------------------------------------

    async def status(self) -> dict[str, Any]:
        """What the Core shows about this station (see docs/api.md)."""
        player: dict[str, Any] = {"running": self._supervisor.running, "shown_source": None}
        sources: list[dict[str, Any]] = []
        system: dict[str, Any] = {
            "uptime_s": station_info.uptime_s(),
            "temp_c": station_info.temperature_c(),
        }
        ptz_status = None
        if self._supervisor.running:
            with contextlib.suppress(PlayerUnavailable):
                ptz_status = await self._player.status()
        if ptz_status is not None and self.config is not None:
            await self._check_states(ptz_status)
            slots = player_conf.slot_sources(
                self.config, self._settings.player.slots, self.assignment
            )
            for entry in ptz_status.get("cameras", []):
                index = int(entry.get("cam", 0)) - 1
                source = slots[index] if 0 <= index < len(slots) else None
                if source is None:
                    continue  # free input
                if entry.get("cam") == ptz_status.get("active"):
                    player["shown_source"] = source.id  # output 1
                sources.append(
                    {
                        "source_id": source.id,
                        **{
                            key: entry.get(key)
                            for key in (
                                "state",
                                "fps",
                                "mbps",
                                "width",
                                "height",
                                "connects",
                                "decode_errors",
                                "last_error",
                                "srt",
                            )
                        },
                    }
                )
            ptz_system = ptz_status.get("system", {})
            system.update(
                {
                    "temp_c": ptz_system.get("temp_c", system["temp_c"]),
                    "mem_available_mb": ptz_system.get("mem_available_kb", 0) // 1024,
                    "cma_free_mb": ptz_system.get("cma_free_kb", 0) // 1024,
                    "cma_total_mb": ptz_system.get("cma_total_kb", 0) // 1024,
                }
            )
            # Each output: screen found or not, source shown (older player: no list).
            player["outputs"] = [
                {
                    "output": item.get("output"),
                    "connected": item.get("connected"),
                    "screen": item.get("screen"),
                    "selected_source": self.selected.get(item.get("output")),
                    "shown_source": _slot_source(slots, item.get("active")),
                }
                for item in ptz_status.get("outputs", [])
            ]
        player["sources"] = sources
        metrics = await asyncio.to_thread(lambda: self._metrics.sample(throttled_flags()))
        return {
            "metrics": metrics,
            "agent_version": __version__,
            "hostname": station_info.hostname(),
            "addresses": station_info.addresses(),
            "config_version": self.config.version if self.config else None,
            "selected_source": self.selected.get(1),
            "player": player,
            "hardware": self._hardware,
            "system": system,
            "control": self._pilot.status() if self._pilot is not None else None,
            # Drivers, input types, gamepad models: the Core keeps the last one.
            "catalog": self._catalog,
        }

    async def report(self, stop: asyncio.Event) -> None:
        """Send the status every status_interval_s (the Core's heartbeat), and
        right after each switch."""
        while not stop.is_set():
            self._report_now.clear()
            try:
                await self._core.post_status(await self.status())
            except CoreUnavailable as exc:
                if str(exc) != self._status_error:  # log each new problem once
                    log.warning("status not delivered: %s", exc)
                self._status_error = str(exc)
            else:
                self._status_error = None
            await self.send_pending()  # gamepad switches made while the Core was away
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
        pilot = (
            asyncio.create_task(self._pilot.run(stop), name="pilot")
            if self._pilot is not None
            else None
        )
        await stop.wait()
        log.info("stopping")
        if pilot is not None:
            await pilot  # stops the cameras it may drive, then closes
        for task in [*tasks, *self._select_tasks.values()]:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._supervisor.stop()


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


def _write_atomic(path: Path, text: str) -> None:
    """Write then rename: the player never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _slot_source(slots: list[Source | None], cam: object) -> str | None:
    """Source id in the player input `cam` (1 = cam1), None for a free input."""
    if not isinstance(cam, int) or not 1 <= cam <= len(slots):
        return None
    source = slots[cam - 1]
    return source.id if source else None


def _label_matches(shown: str, wanted: str) -> bool:
    """The player cuts texts longer than LABEL_MAX_BYTES (on a UTF-8 boundary)."""
    if shown == wanted:
        return True
    return len(wanted.encode()) > LABEL_MAX_BYTES and wanted.startswith(shown)
