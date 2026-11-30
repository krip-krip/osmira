"""Feedback to the operator on the input devices (ADR 0016 §6).

- Indicator (light bar), first that applies: WARNING when there is no camera
  to control or when its driver is in error; PGM or PVW when the controlled
  camera has that tally (from the Core); READY otherwise. Re-evaluated every
  `period_s`, when a device appears and when `refresh()` is called (tally
  change); sent only when it changes.
- Pulse (rumble): CONFIRM when a device recalls a preset, STORED when it
  stores one, ERROR on every device when the controlled camera starts
  refusing or missing commands (once per problem, not at every retry).
  Only when `rumble(source, pulse)` is true (profile settings, each off by
  default).

Knows no device model: the input module turns these into colours and rumbles.
"""

import asyncio
from collections.abc import Callable

from osmiracam_agent.control.actions import Action, PresetRecall, PresetStore
from osmiracam_agent.control.controller import Controller
from osmiracam_agent.control.drivers.base import CameraDriver
from osmiracam_agent.control.inputs import base
from osmiracam_agent.control.inputs.base import Indicator, Pulse


class Feedback:
    def __init__(
        self,
        controller: Controller,
        module: base.InputModule,
        rumble: Callable[[str, Pulse], bool] = lambda source, pulse: True,
        period_s: float = 0.25,
        tally: Callable[[str], str] = lambda camera_id: "off",
    ) -> None:
        self._controller = controller
        self._tally = tally
        self._rumble = rumble
        self._module = module
        self._period_s = period_s
        self._devices: set[str] = set()  # sources of the connected devices
        self._shown: dict[str, Indicator] = {}  # source -> indicator sent
        self._driver: CameraDriver | None = None
        self._errors_seen = 0
        self._in_error = False

    async def on_event(self, event: base.InputEvent) -> None:
        """To be called with every input event, before the mapping."""
        match event:
            case base.DeviceAdded(source=source):
                self._devices.add(source)
                self._shown.pop(source, None)
                self.refresh()
            case base.DeviceLost(source=source):
                self._devices.discard(source)
                self._shown.pop(source, None)

    async def on_action(self, source: str, action: Action) -> None:
        """To be called with every action of the mapping."""
        match action:
            case PresetRecall():
                self._pulse(source, Pulse.CONFIRM)
            case PresetStore():
                self._pulse(source, Pulse.STORED)

    def indicator(self) -> Indicator:
        driver = self._target_driver()
        if driver is None or driver.last_error is not None:
            return Indicator.WARNING
        target = self._controller.target
        match self._tally(target) if target is not None else "off":
            case "pgm":
                return Indicator.PGM
            case "pvw":
                return Indicator.PVW
        return Indicator.READY

    def refresh(self) -> None:
        self._check_errors()
        indicator = self.indicator()
        for source in self._devices:
            if self._shown.get(source) != indicator:
                self._shown[source] = indicator
                self._module.set_indicator(source, indicator)

    async def run(self) -> None:
        """Refresh until cancelled."""
        while True:
            self.refresh()
            await asyncio.sleep(self._period_s)

    def _pulse(self, source: str, pulse: Pulse) -> None:
        if self._rumble(source, pulse):
            self._module.pulse(source, pulse)

    def _target_driver(self) -> CameraDriver | None:
        target = self._controller.target
        return self._controller.driver(target) if target is not None else None

    def _check_errors(self) -> None:
        driver = self._target_driver()
        if driver is not self._driver:  # another camera: start again
            self._driver = driver
            self._errors_seen = driver.error_count if driver else 0
            self._in_error = False
            return
        if driver is None:
            return
        new_errors = driver.error_count > self._errors_seen
        if new_errors and not self._in_error:
            for source in self._devices:
                self._pulse(source, Pulse.ERROR)
        self._errors_seen = driver.error_count
        self._in_error = driver.last_error is not None
