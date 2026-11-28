"""Controller: applies generic actions to the controlled camera (ADR 0015).

Knows no device and no camera brand. It keeps:
- one driver per camera this station may control (right "control");
- the controlled camera (the target), the shown one by default;
- for each axis, the latest speed and the device (source) that set it: the
  last command wins, axis by axis.

Dead-man safety (docs/pilotage.md): a stop is sent when a device is lost,
when the target changes (to the old camera), when a camera is no longer
controllable, when the controller starts or a camera becomes controllable
(covers a previous crash) and when it closes.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import (
    Action,
    AutoFocus,
    Axis,
    PresetRecall,
    PresetStore,
    SelectCamera,
    Speed,
    Stop,
)
from osmiracam_agent.control.drivers.base import CameraDriver, ControlParams

log = logging.getLogger(__name__)

CreateDriver = Callable[[ControlParams], CameraDriver]
OnSelect = Callable[[SelectCamera], Awaitable[None]]


class Controller:
    def __init__(
        self,
        create_driver: CreateDriver = drivers.create,
        on_select: OnSelect | None = None,
        stop_timeout_s: float = 2.0,
    ) -> None:
        self._create_driver = create_driver
        self._on_select = on_select
        self._stop_timeout_s = stop_timeout_s
        self._params: dict[str, ControlParams] = {}
        self._drivers: dict[str, CameraDriver] = {}
        self._target: str | None = None
        self._axes: dict[Axis, tuple[float, str]] = {}  # axis -> (speed, source)
        self._started = False

    @property
    def target(self) -> str | None:
        return self._target

    def driver(self, camera_id: str) -> CameraDriver | None:
        return self._drivers.get(camera_id)

    # --- cameras and target ---------------------------------------------------

    async def set_cameras(self, cameras: dict[str, ControlParams]) -> None:
        """Cameras this station may control now. Drivers of removed or changed
        cameras are stopped and closed; new ones are created and started."""
        for camera_id in list(self._drivers):
            if cameras.get(camera_id) != self._params[camera_id]:
                await self._remove(camera_id)
        for camera_id, params in cameras.items():
            if camera_id in self._drivers:
                continue
            try:
                driver = self._create_driver(params)
            except drivers.UnknownDriver:
                log.warning(
                    "camera %s: unknown driver %r, not controllable", camera_id, params.driver
                )
                continue
            except ValueError as exc:  # invalid control settings, e.g. no address
                log.warning("camera %s: %s, not controllable", camera_id, exc)
                continue
            driver.start()
            if self._started:
                # Became controllable while running: stopped first, like at start-up
                # (a previous run may have left it moving).
                driver.request_stop()
            self._drivers[camera_id] = driver
            self._params[camera_id] = params

    async def set_target(self, camera_id: str | None) -> None:
        """Control another camera (None: none). The old one is stopped first."""
        if camera_id not in self._drivers:
            camera_id = None  # not controllable by this station
        if camera_id == self._target:
            return
        old = self._drivers.get(self._target) if self._target else None
        if old is not None:
            old.request_stop()
        self._axes.clear()
        self._target = camera_id

    async def _remove(self, camera_id: str) -> None:
        if camera_id == self._target:
            self._target = None
            self._axes.clear()
        driver = self._drivers.pop(camera_id)
        del self._params[camera_id]
        await driver.close(self._stop_timeout_s)

    # --- actions --------------------------------------------------------------

    async def handle(self, source: str, action: Action) -> None:
        """Apply one action coming from a device (`source`)."""
        if isinstance(action, SelectCamera):
            if self._on_select is not None:
                await self._on_select(action)
            return
        driver = self._drivers.get(self._target) if self._target else None
        if driver is None:
            return  # nothing to control
        match action:
            case Speed(axis=axis, value=value):
                self._axes[axis] = (value, source)
                driver.set_speeds({axis: value})
            case Stop():
                self._axes.clear()
                driver.request_stop()
            case PresetRecall(number=number):
                driver.preset_recall(number)
            case PresetStore(number=number):
                driver.preset_store(number)
            case AutoFocus(on=on):
                driver.autofocus(on)

    async def device_lost(self, source: str) -> None:
        """A device vanished: stop the axes it was moving."""
        lost = [axis for axis, (_, owner) in self._axes.items() if owner == source]
        if not lost:
            return
        for axis in lost:
            del self._axes[axis]
        driver = self._drivers.get(self._target) if self._target else None
        if driver is None:
            return
        log.warning("device %s lost: stopping %s", source, ", ".join(lost))
        if any(value != 0 for value, _ in self._axes.values()):
            driver.set_speeds(dict.fromkeys(lost, 0.0))  # another device still moves
        else:
            driver.request_stop()  # priority stop, retried until taken

    # --- life cycle -----------------------------------------------------------

    async def start(self) -> None:
        """Stop every controllable camera: a previous run may have crashed
        while a camera was moving. The stops are queued before the first
        await: any command given after start() was called goes after them."""
        self._started = True
        for driver in self._drivers.values():
            driver.request_stop()
        results = await asyncio.gather(
            *(d.wait_stopped(self._stop_timeout_s) for d in self._drivers.values())
        )
        for camera_id, ok in zip(self._drivers, results, strict=True):
            if not ok:
                log.warning("camera %s: start-up stop not confirmed", camera_id)

    async def close(self) -> None:
        """Stop every camera, then close the drivers."""
        await asyncio.gather(*(d.close(self._stop_timeout_s) for d in self._drivers.values()))
        self._drivers.clear()
        self._params.clear()
        self._target = None
        self._axes.clear()
