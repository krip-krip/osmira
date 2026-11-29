"""Camera control inside the agent (ADR 0015, 0016).

Puts together what control/ provides: gamepads (evdev) → operator feedback
→ mapping (profile from the Core, or the built-in one) → controller → camera
drivers. The agent tells it:
- the configuration: which cameras this station may control (their
  "control" block), the gamepad profile, the output the gamepad follows;
- the camera shown on that output: it becomes the controlled camera (the
  old one is stopped first);
- the tally of each camera (`tally_of`, `refresh_feedback()` when it
  changes): the light bar turns red (PGM) or green (PVW).
A camera switch asked on the gamepad goes back to the agent (`on_switch`),
which switches the picture and tells the Core.

Never depends on the Core: everything comes from the configuration the agent
keeps locally.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from osmiracam_agent.control import drivers, profiles
from osmiracam_agent.control.actions import Action, SelectCamera
from osmiracam_agent.control.controller import Controller, CreateDriver
from osmiracam_agent.control.feedback import Feedback
from osmiracam_agent.control.inputs.base import InputEvent, InputModule, Pulse
from osmiracam_agent.control.mapping import Mapper, Profile, ProfileError
from osmiracam_agent.station_config import StationConfig

log = logging.getLogger(__name__)

OnSwitch = Callable[[SelectCamera], Awaitable[None]]


def _evdev() -> InputModule:
    from osmiracam_agent.control.inputs.linux_evdev import EvdevInput

    return EvdevInput()


class Pilot:
    def __init__(
        self,
        allow_store: bool = True,
        input_module: InputModule | None = None,
        create_driver: CreateDriver | None = None,
        stop_timeout_s: float = 2.0,
    ) -> None:
        self.on_switch: OnSwitch | None = None  # set by the agent
        self.tally_of: Callable[[str], str] = lambda camera_id: "off"  # set by the agent
        self._controller = Controller(
            create_driver=create_driver or drivers.create,
            on_select=self._switch,
            stop_timeout_s=stop_timeout_s,
        )
        self._module = input_module if input_module is not None else _evdev()
        self._mapper = Mapper(profiles.builtin(), self._emit, self._lost, allow_store)
        self._feedback = Feedback(
            self._controller,
            self._module,
            rumble=self._wants_rumble,
            tally=lambda camera_id: self.tally_of(camera_id),
        )
        self._profile_data: dict[str, Any] | None = None
        self.output = 1  # video output whose camera the gamepad drives

    @property
    def target(self) -> str | None:
        """Camera driven now (None: nothing to drive)."""
        return self._controller.target

    # --- what the agent tells ---------------------------------------------------------

    async def apply(self, config: StationConfig) -> None:
        """Controllable cameras, gamepad profile and followed output of a new
        configuration. Then the agent calls follow()."""
        await self._controller.set_cameras(
            {c.id: c.control for c in config.cameras if c.control is not None}
        )
        self.output = config.input_output
        if config.input_profile != self._profile_data:
            self._profile_data = config.input_profile
            await self._mapper.set_profiles(self._profiles(config.input_profile))

    async def follow(self, camera_id: str | None) -> None:
        """The camera shown on the followed output: drive it if this station
        may (the camera driven before is stopped first)."""
        if camera_id != self._controller.target:
            await self._controller.set_target(camera_id)
            if self._controller.target is not None:
                log.info("driving camera %s", self._controller.target)
            elif camera_id is not None:
                log.info("camera %s shown, not controllable from this station", camera_id)

    def refresh_feedback(self) -> None:
        """A tally changed: update the light bar now rather than at the next period."""
        self._feedback.refresh()

    @staticmethod
    def _profiles(data: dict[str, Any] | None) -> list[Profile]:
        if data is None:
            return profiles.builtin()
        try:
            return [Profile.from_dict(data)]
        except ProfileError as exc:
            log.error("gamepad profile from the Core refused (%s): built-in profile used", exc)
            return profiles.builtin()

    # --- events, actions ----------------------------------------------------------------

    async def _on_event(self, event: InputEvent) -> None:
        await self._feedback.on_event(event)
        await self._mapper.handle(event)

    async def _emit(self, source: str, action: Action) -> None:
        await self._controller.handle(source, action)
        await self._feedback.on_action(source, action)

    async def _lost(self, source: str) -> None:
        await self._controller.device_lost(source)

    async def _switch(self, action: SelectCamera) -> None:
        if self.on_switch is not None:
            await self.on_switch(action)

    def _wants_rumble(self, source: str, pulse: Pulse) -> bool:
        profile = self._mapper.profile(source)
        return profile is not None and profile.rumble.wanted(pulse)

    # --- life cycle ---------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        """Stop the controllable cameras (a previous run may have crashed), read
        the gamepads until `stop`, then stop every camera and close."""
        starting = asyncio.create_task(self._controller.start())
        await asyncio.sleep(0)  # start() queues its stops before the first event
        tasks = [
            asyncio.create_task(self._module.run(self._on_event), name="gamepads"),
            asyncio.create_task(self._feedback.run(), name="feedback"),
        ]
        try:
            await stop.wait()
        finally:
            for task in [*tasks, starting]:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await self._controller.close()  # stop confirmed (or logged), then close

    def status(self) -> dict[str, Any]:
        """Part of the station status sent to the Core."""
        target = self._controller.target
        driver = self._controller.driver(target) if target else None
        return {
            "output": self.output,
            "camera_id": target,
            "camera_error": driver.last_error if driver else None,
            "devices": [
                {"source": source, "profile": p.id if (p := self._mapper.profile(source)) else None}
                for source in self._mapper.sources
            ],
        }
