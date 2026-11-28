"""Generic input events, the only language between input modules and mapping.

An input module finds its devices and turns what they send into these
events. Codes are evdev-style names ("ABS_X", "BTN_SOUTH") whatever the
module, so that profiles never depend on how a device is read.

Feedback to the operator goes the other way: a state to show (Indicator, the
light bar of a DualShock 4) and short signals (Pulse, a rumble). A module
that cannot show them ignores them.
"""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

Kind = Literal["gamepad", "keyboard", "other"]


@dataclass(frozen=True)
class DeviceInfo:
    name: str
    vendor: int
    product: int
    kind: Kind
    path: str = ""

    @property
    def usb_id(self) -> str:
        return f"{self.vendor:04x}:{self.product:04x}"


@dataclass(frozen=True)
class DeviceAdded:
    source: str  # stable id of the device, e.g. "evdev:054c:09cc:usb-0000:01:00.0-1.3/input3"
    info: DeviceInfo


@dataclass(frozen=True)
class Axis:
    source: str
    code: str  # "ABS_X"...
    value: float  # -1..1 (a trigger at rest is -1)


@dataclass(frozen=True)
class Button:
    source: str
    code: str  # "BTN_SOUTH"...
    pressed: bool


@dataclass(frozen=True)
class DeviceLost:
    """Unplugged or unreadable, or the module stopped: the controller stops
    what it was moving."""

    source: str
    closed: bool = False  # True: the module was stopped, the device is still there


InputEvent = DeviceAdded | Axis | Button | DeviceLost
Emit = Callable[[InputEvent], Awaitable[None]]


class Indicator(StrEnum):
    """State shown on the device (light bar)."""

    READY = "ready"  # controlling a camera that answers
    WARNING = "warning"  # no camera to control, or it does not answer
    PGM = "pgm"  # controlled camera on air (tally, later)
    PVW = "pvw"  # controlled camera in preview (tally, later)
    OFF = "off"


class Pulse(StrEnum):
    """Short signal felt by the operator (rumble)."""

    CONFIRM = "confirm"  # preset recalled
    STORED = "stored"  # preset stored
    ERROR = "error"  # the camera refused or missed a command


class InputModule(ABC):
    name: ClassVar[str]  # "evdev"...
    label: ClassVar[str]

    @abstractmethod
    async def run(self, emit: Emit) -> None:
        """Find devices and emit their events until cancelled. A device is
        always announced (DeviceAdded) before its events, and DeviceLost is
        emitted when it goes away."""

    def set_indicator(self, source: str, indicator: Indicator) -> None:  # noqa: B027
        """Show a state on the device; ignored by modules that cannot."""

    def pulse(self, source: str, pulse: Pulse) -> None:  # noqa: B027
        """Give a short signal on the device; ignored by modules that cannot."""
