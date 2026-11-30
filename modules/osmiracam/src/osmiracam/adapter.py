"""Adapter of OsmiraCam for the Osmira agent (ADR 0019).

Thin on purpose: it builds the pieces (player process and its HTTP client,
the camera control), hands them the configuration and the events, and gives
the agent the status. The work is done in instance.py and pilot.py.

Stop order matters: the camera control stops first (every controllable
camera receives a stop), then the player.
"""

import asyncio
import logging
from typing import Any, ClassVar

import httpx2
from osmira_agent.adapter import Event, InstanceContext
from osmira_agent.process import Spawner, Supervisor, spawner

from osmiracam import __version__, settings
from osmiracam.control.catalog import build_catalog
from osmiracam.instance import OsmiraCamInstance
from osmiracam.pilot import Pilot
from osmiracam.player_client import PlayerClient

log = logging.getLogger(__name__)


class OsmiraCamAdapter:
    module: ClassVar[str] = "osmiracam"
    version: ClassVar[str] = __version__
    # Key "ptzview": the Core stores the player's figures under this name
    # until its database is rebuilt (ADR 0019 step 4).
    processes: ClassVar[dict[str, str]] = {"ptzview": "osmiracam-player"}

    def __init__(
        self,
        context: InstanceContext,
        module_settings: dict[str, Any],
        *,
        spawn: Spawner | None = None,
        player_http: httpx2.AsyncClient | None = None,
        pilot: Pilot | None = None,
    ) -> None:
        """`spawn`, `player_http`, `pilot`: replaced by fakes in tests."""
        self._settings = settings.load(module_settings, context.settings_dir, context.state_dir)
        player = self._settings.player
        self._http = player_http or httpx2.AsyncClient(
            # Local player: short timeout, and never through an HTTP proxy.
            base_url=f"http://127.0.0.1:{player.http_port}",
            timeout=1.0,
            trust_env=False,
        )
        if pilot is None and self._settings.control.enabled:
            pilot = Pilot(allow_store=self._settings.control.allow_preset_store)
        self._pilot = pilot
        self.instance = OsmiraCamInstance(
            self._settings,
            context,
            Supervisor(
                spawn or spawner([str(player.binary), str(player.conf_path)]),
                restart_delay_s=player.restart_delay_s,
                stop_timeout_s=player.stop_timeout_s,
                name="osmiracam-player",
            ),
            PlayerClient(self._http),
            pilot=pilot,
        )
        self._stop_pilot = asyncio.Event()
        self._pilot_task: asyncio.Task[None] | None = None

    @staticmethod
    def catalog() -> dict[str, Any]:
        """Camera drivers, input types, gamepad models, declarative engines."""
        return build_catalog()

    async def apply_config(self, config: dict[str, Any]) -> None:
        await self.instance.apply(config)

    async def start(self) -> None:
        if self._pilot is not None:
            # Stops the controllable cameras first (a previous run may have
            # crashed), then reads the gamepads until stop().
            self._pilot_task = asyncio.create_task(self._pilot.run(self._stop_pilot), name="pilot")

    async def handle_event(self, event: Event) -> None:
        await self.instance.on_event(event)

    async def status(self) -> dict[str, Any]:
        return await self.instance.status()

    async def stop(self) -> None:
        if self._pilot_task is not None:
            self._stop_pilot.set()
            try:
                await self._pilot_task  # every camera stopped (or logged), then closed
            except Exception:
                log.exception("camera control ended with an error")
            self._pilot_task = None
        try:
            await self.instance.close()
        finally:
            await self._http.aclose()
