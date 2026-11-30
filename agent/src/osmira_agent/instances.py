"""One instance of a module on this node, run through its adapter.

Every call to the adapter is guarded: an exception marks the instance as
failed; it is then stopped (stop() leaves a safe state) and a new adapter
starts after a pause with the last configuration. The other instances and
the agent are not affected.
"""

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Any

from osmira_agent.adapter import AdapterClass, Event, InstanceContext, ModuleAdapter

log = logging.getLogger(__name__)


class Instance:
    def __init__(
        self,
        instance_id: str,
        module: str,
        adapter_class: AdapterClass | None,
        context: InstanceContext,
        settings: dict[str, Any],
        restart_delay_s: float,
    ) -> None:
        self.id = instance_id
        self.module = module
        self._class = adapter_class
        self._context = context
        self._settings = settings
        self._restart_delay_s = restart_delay_s
        self._adapter: ModuleAdapter | None = None
        self._lock = asyncio.Lock()
        self._restart_task: asyncio.Task[None] | None = None
        self.config: dict[str, Any] | None = None
        self.version: str | None = None
        # "missing" (no adapter on this node), "idle", "running", "failed", "stopped".
        self.state = "missing" if adapter_class is None else "idle"
        self.error: str | None = (
            f"module {module} is not installed on this node" if adapter_class is None else None
        )
        self.starts = 0

    @property
    def adapter(self) -> ModuleAdapter | None:
        """The running adapter (None if missing, failed or stopped)."""
        return self._adapter if self.state == "running" else None

    @property
    def state_dir(self) -> Path:
        return self._context.state_dir

    # --- what the agent calls -----------------------------------------------------

    async def apply(self, config: dict[str, Any], version: str) -> None:
        """A configuration (the first one starts the instance)."""
        async with self._lock:
            self.config, self.version = config, version
            if self.state == "running" and self._adapter is not None:
                try:
                    await self._adapter.apply_config(config)
                except Exception as exc:
                    self._fail("apply_config", exc)
            elif self.state == "idle":
                await self._start()

    async def handle_event(self, event: Event) -> None:
        adapter = self.adapter
        if adapter is None:
            return
        try:
            await adapter.handle_event(event)
        except Exception as exc:
            self._fail(f"event {event.name}", exc)

    async def status(self) -> dict[str, Any] | None:
        adapter = self.adapter
        if adapter is None:
            return None
        try:
            return await adapter.status()
        except Exception as exc:
            self._fail("status", exc)
            return None

    def summary(self) -> dict[str, Any]:
        """Short state of the instance, sent in the node status."""
        return {
            "id": self.id,
            "module": self.module,
            "state": self.state,
            "config_version": self.version,
            "error": self.error,
        }

    async def stop(self) -> None:
        if self._restart_task is not None:
            self._restart_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._restart_task
        async with self._lock:
            await self._stop_adapter()
            if self.state != "missing":
                self.state = "stopped"

    # --- inside -------------------------------------------------------------------

    async def _start(self) -> None:
        assert self._class is not None and self.config is not None
        self._context.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._adapter = self._class(self._context, self._settings)
            await self._adapter.apply_config(self.config)
            await self._adapter.start()
        except Exception as exc:
            self._fail("start", exc)
            return
        self.state, self.error = "running", None
        self.starts += 1
        log.info("instance %s (%s) running", self.id, self.module)

    async def _stop_adapter(self) -> None:
        adapter, self._adapter = self._adapter, None
        if adapter is None:
            return
        try:
            await adapter.stop()
        except Exception:
            log.exception("instance %s: stop failed", self.id)

    def _fail(self, during: str, exc: BaseException) -> None:
        log.error("instance %s (%s) failed during %s: %r", self.id, self.module, during, exc)
        log.debug("instance %s failure", self.id, exc_info=exc)
        self.state, self.error = "failed", f"{during}: {exc!r}"[:300]
        if self._restart_task is None or self._restart_task.done():
            self._restart_task = asyncio.create_task(self._restart(), name=f"restart-{self.id}")

    async def _restart(self) -> None:
        async with self._lock:
            await self._stop_adapter()
        await asyncio.sleep(self._restart_delay_s)
        async with self._lock:
            if self.state != "failed":
                return  # stopped meanwhile
            log.info("starting instance %s again", self.id)
            self.state = "idle"
            await self._start()
