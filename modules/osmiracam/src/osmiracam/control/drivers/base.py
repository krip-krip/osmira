"""Common base of the camera drivers (ADR 0015).

A driver only translates to its protocol (the `_send_*` methods). The base
does what is the same for every brand:
- rate limit: only the latest wanted speeds are sent, at most every
  `min_interval_s`, and only when they changed; intermediate values are
  skipped, never queued;
- one-shot commands (presets, autofocus) are sent in order;
- stop goes before anything else and is retried until the camera takes it;
- focus held at a non-zero speed is sent again every `focus_repeat_s` when a
  driver sets it (cameras whose focus only takes positions: the driver turns
  each repeat into a small step);
- errors are kept in `last_error`; a warning is logged when a problem starts
  (not at every retry, even if the reason changes), then "answers again".
"""

import asyncio
import contextlib
import logging
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from osmiracam.control.actions import Axis, clamp

log = logging.getLogger(__name__)


class CameraError(Exception):
    """The camera refused a command or did not answer."""


@dataclass(frozen=True)
class Capabilities:
    pan_tilt: bool = False
    zoom: bool = False
    focus: bool = False
    autofocus: bool = False
    presets: int = 0  # number of presets, 0 = none


@dataclass(frozen=True)
class OptionSpec:
    """One driver-specific setting, stored in control.options in the Core."""

    name: str
    type: Literal["int", "float", "bool", "str", "choice"]
    label: str
    default: object = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class ControlParams:
    """How to reach a camera: the control block of the Core."""

    driver: str
    host: str | None = None
    port: int | None = None
    username: str | None = None
    password: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    # Declarative driver (ADR 0018): its definition, sent by the Core. None:
    # a built-in driver of this agent, found by name.
    definition: dict[str, Any] | None = None


# Axis groups sent by one command each: pan and tilt travel together.
_GROUPS: tuple[tuple[Axis, ...], ...] = ((Axis.PAN, Axis.TILT), (Axis.ZOOM,), (Axis.FOCUS,))


class CameraDriver(ABC):
    name: ClassVar[str]  # value of control.driver, e.g. "panasonic_aw"
    label: ClassVar[str]  # shown in the Core's list
    capabilities: ClassVar[Capabilities] = Capabilities()
    options: ClassVar[tuple[OptionSpec, ...]] = ()
    # Between two commands, set by the brand; a driver may set it per camera
    # (instance attribute, e.g. from an option).
    min_interval_s: float = 0.05
    retry_s: ClassVar[float] = 0.5  # wait after a failed command
    # None: a focus speed is sent once, like the other axes. A number: while
    # the wanted focus speed is not 0, it is sent again after that many
    # seconds (counted from the start of the previous send), after pan/tilt
    # and zoom.
    focus_repeat_s: ClassVar[float | None] = None

    def __init__(self, params: ControlParams) -> None:
        self.params = params
        self.last_error: str | None = None
        self.error_count = 0  # commands refused or lost since the start
        self._wanted: dict[Axis, float] = dict.fromkeys(Axis, 0.0)
        # Assumed stopped at first; the controller sends an explicit stop at start-up.
        self._sent: dict[Axis, float] = dict.fromkeys(Axis, 0.0)
        self._oneshots: deque[Callable[[], Awaitable[None]]] = deque()
        self._stop_pending = False
        self._stopped = asyncio.Event()
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()  # set when nothing is left to send
        self._idle.set()
        self._last_send = float("-inf")
        self._focus_sent_at = float("-inf")
        self._task: asyncio.Task[None] | None = None

    # --- what a driver writes -------------------------------------------------

    @abstractmethod
    async def _send_pan_tilt(self, pan: float, tilt: float) -> None: ...

    async def _send_zoom(self, speed: float) -> None:
        raise CameraError("zoom not supported")

    async def _send_focus(self, speed: float) -> None:
        raise CameraError("focus not supported")

    async def _send_preset_recall(self, number: int) -> None:
        raise CameraError("presets not supported")

    async def _send_preset_store(self, number: int) -> None:
        raise CameraError("presets not supported")

    async def _send_autofocus(self, on: bool) -> None:
        raise CameraError("autofocus not supported")

    async def _send_stop(self) -> None:
        """Stop every axis. Default: one command per supported group."""
        await self._send_pan_tilt(0.0, 0.0)
        if self.capabilities.zoom:
            await self._paced()
            await self._send_zoom(0.0)
        if self.capabilities.focus:
            await self._paced()
            await self._send_focus(0.0)

    # --- what the controller calls --------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"driver {self.name}")

    def set_speeds(self, speeds: dict[Axis, float]) -> None:
        """Wanted speed of some axes; does not wait. Only the latest is sent."""
        for axis, value in speeds.items():
            self._wanted[axis] = clamp(value)
        self._kick()

    def preset_recall(self, number: int) -> None:
        self._oneshot(lambda: self._send_preset_recall(number))

    def preset_store(self, number: int) -> None:
        self._oneshot(lambda: self._send_preset_store(number))

    def autofocus(self, on: bool) -> None:
        self._oneshot(lambda: self._send_autofocus(on))

    def request_stop(self) -> None:
        """Stop every axis as soon as possible, before anything else; does not wait."""
        self._wanted = dict.fromkeys(Axis, 0.0)
        self._stop_pending = True
        self._stopped.clear()
        self._kick()

    async def stop(self, timeout: float | None = None) -> bool:
        """Stop and wait until the camera took it. False if timeout was reached."""
        self.request_stop()
        return await self.wait_stopped(timeout)

    async def wait_stopped(self, timeout: float | None = None) -> bool:
        """Wait until the stop already requested was taken by the camera,
        without asking a new one (speeds given meanwhile are kept)."""
        try:
            await asyncio.wait_for(self._stopped.wait(), timeout)
        except TimeoutError:
            return False
        return True

    async def flush(self, timeout: float | None = None) -> bool:
        """Wait until every pending command was sent (or failed)."""
        try:
            await asyncio.wait_for(self._idle.wait(), timeout)
        except TimeoutError:
            return False
        return True

    async def close(self, timeout: float = 2.0, stop: bool = True) -> None:
        """Stop the camera (waiting at most `timeout`), then end the driver.
        stop=False only for tools that must not interrupt a preset move."""
        if stop and self._task is not None and not await self.stop(timeout):
            log.warning("%s %s: stop not confirmed before closing", self.name, self.params.host)
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    # --- sending loop ---------------------------------------------------------

    def _oneshot(self, command: Callable[[], Awaitable[None]]) -> None:
        self._oneshots.append(command)
        self._kick()

    def _kick(self) -> None:
        self._idle.clear()
        self._wake.set()

    async def _paced(self) -> None:
        """Wait until min_interval_s has passed since the last command."""
        loop = asyncio.get_running_loop()
        delay = self._last_send + self.min_interval_s - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        self._last_send = loop.time()

    def _changed_group(self) -> tuple[Axis, ...] | None:
        for group in _GROUPS:
            if group != (Axis.PAN, Axis.TILT) and not self._supports(group[0]):
                continue
            if any(self._sent[a] != self._wanted[a] for a in group):
                return group
        if self._focus_repeat_delay() == 0:
            return (Axis.FOCUS,)
        return None

    def _focus_repeat_delay(self) -> float | None:
        """Seconds before the held focus speed is due again; None: nothing to repeat."""
        if (
            self.focus_repeat_s is None
            or not self.capabilities.focus
            or self._wanted[Axis.FOCUS] == 0
            or self._sent[Axis.FOCUS] != self._wanted[Axis.FOCUS]
        ):
            return None
        due = self._focus_sent_at + self.focus_repeat_s
        return max(0.0, due - asyncio.get_running_loop().time())

    async def _wait_for_work(self) -> None:
        """Wait for a new request, or for the next repeat of a held focus speed."""
        delay = self._focus_repeat_delay()
        if delay is None:
            await self._wake.wait()
        else:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), delay)
        self._wake.clear()

    def _supports(self, axis: Axis) -> bool:
        caps = self.capabilities
        return {Axis.ZOOM: caps.zoom, Axis.FOCUS: caps.focus}.get(axis, caps.pan_tilt)

    async def _run(self) -> None:
        while True:
            await self._wait_for_work()
            while True:
                try:
                    if not await self._send_next():
                        if not self._wake.is_set():
                            self._idle.set()
                        break
                except CameraError as exc:
                    self._error(exc)
                    await asyncio.sleep(self.retry_s)

    async def _send_next(self) -> bool:
        """Send the most urgent pending command; False when nothing is left."""
        if self._stop_pending:
            await self._paced()
            await self._send_stop()
            self._sent = dict.fromkeys(Axis, 0.0)
            self._stop_pending = False
            self._stopped.set()
            self._ok()
            return True
        if self._oneshots:
            command = self._oneshots.popleft()  # a failed one-shot is not retried
            await self._paced()
            await command()
            self._ok()
            return True
        group = self._changed_group()
        if group is None:
            return False
        values = {a: self._wanted[a] for a in group}
        await self._paced()
        if group == (Axis.PAN, Axis.TILT):
            await self._send_pan_tilt(values[Axis.PAN], values[Axis.TILT])
        elif group == (Axis.ZOOM,):
            await self._send_zoom(values[Axis.ZOOM])
        else:
            self._focus_sent_at = asyncio.get_running_loop().time()
            await self._send_focus(values[Axis.FOCUS])
        self._sent.update(values)
        self._ok()
        return True

    def _error(self, exc: CameraError) -> None:
        self.error_count += 1
        if self.last_error is None:  # a problem starts: say it once
            log.warning("%s %s: %s", self.name, self.params.host, exc)
        elif str(exc) != self.last_error:
            log.debug("%s %s: %s", self.name, self.params.host, exc)
        self.last_error = str(exc)

    def _ok(self) -> None:
        if self.last_error is not None:
            log.info("%s %s: camera answers again", self.name, self.params.host)
        self.last_error = None
