"""Generic input events, the only language between input modules and mapping.

An input module finds its devices and turns what they send into these
events. Codes are evdev-style names ("ABS_X", "BTN_SOUTH") whatever the
module, so that profiles never depend on how a device is read.
"""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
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
    """Unplugged or unreadable: the controller stops what it was moving."""

    source: str


InputEvent = DeviceAdded | Axis | Button | DeviceLost
Emit = Callable[[InputEvent], Awaitable[None]]


class InputModule(ABC):
    name: ClassVar[str]  # "evdev"...
    label: ClassVar[str]

    @abstractmethod
    async def run(self, emit: Emit) -> None:
        """Find devices and emit their events until cancelled. A device is
        always announced (DeviceAdded) before its events, and DeviceLost is
        emitted when it goes away."""
