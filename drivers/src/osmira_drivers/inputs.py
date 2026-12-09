"""Input drivers of the release: the input devices a module can read.

For each model: its controls (with the codes the module reads), how it is
connected and its default profile. The reading code lives in the module
(osmiracam.control.inputs); the Core draws the device on the profile editor.

Sony DualShock 4: codes of the Linux kernel driver (hid-playstation),
confirmed on the bench (docs/mesures/2026-11-28-ds4-pi.md). Default profile
from the bench tests of 2026-11-28: sticks up = -1 (tilt and zoom inverted),
dead zone 0.15, linear zoom, focus limited to 0.4, D-pad left/right =
previous/next source, no stop button, no rumble.
"""

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ControlKind = Literal["stick", "trigger", "button", "dpad"]


class UnknownInputDriver(KeyError):
    """No input driver of that id in this release."""


@dataclass(frozen=True)
class Control:
    id: str  # stable name used by the Core's drawing, e.g. "left_stick_x"
    code: str  # evdev code, e.g. "ABS_X"
    label: str
    kind: ControlKind

    @property
    def is_axis(self) -> bool:
        return self.code.startswith("ABS_")


@dataclass(frozen=True)
class InputDriverInfo:
    id: str  # e.g. "ds4", stored in the input profiles
    label: str
    connection: str  # shown in the Core, e.g. "USB"
    input: str  # input module that reads it, e.g. "evdev"
    usb_ids: tuple[str, ...]  # "vendor:product"
    controls: tuple[Control, ...]
    default_profile: dict[str, Any] = field(default_factory=dict)

    def control(self, code: str) -> Control | None:
        return next((c for c in self.controls if c.code == code), None)

    def as_dict(self) -> dict[str, Any]:
        """JSON form, as in the Core's API and the nodes' catalogs."""
        return asdict(self)


_STICK = {"deadzone": 0.15, "curve": 2.0}
_TRIGGER = {"range": "trigger", "deadzone": 0.05, "max_speed": 0.4}
_DS4_USB = ("054c:05c4", "054c:09cc")  # first and second generation

DS4 = InputDriverInfo(
    id="ds4",
    label="Sony DualShock 4",
    connection="USB",
    input="evdev",
    usb_ids=_DS4_USB,
    controls=(
        Control("left_stick_x", "ABS_X", "Left stick, left/right", "stick"),
        Control("left_stick_y", "ABS_Y", "Left stick, up/down", "stick"),
        Control("right_stick_x", "ABS_RX", "Right stick, left/right", "stick"),
        Control("right_stick_y", "ABS_RY", "Right stick, up/down", "stick"),
        Control("l2_axis", "ABS_Z", "L2 (pressure)", "trigger"),
        Control("r2_axis", "ABS_RZ", "R2 (pressure)", "trigger"),
        Control("dpad_x", "ABS_HAT0X", "D-pad, left/right", "dpad"),
        Control("dpad_y", "ABS_HAT0Y", "D-pad, up/down", "dpad"),
        Control("cross", "BTN_SOUTH", "Cross ✕", "button"),
        Control("circle", "BTN_EAST", "Circle ○", "button"),
        Control("square", "BTN_WEST", "Square □", "button"),
        Control("triangle", "BTN_NORTH", "Triangle △", "button"),
        Control("l1", "BTN_TL", "L1", "button"),
        Control("r1", "BTN_TR", "R1", "button"),
        Control("l2", "BTN_TL2", "L2 (pressed)", "button"),
        Control("r2", "BTN_TR2", "R2 (pressed)", "button"),
        Control("share", "BTN_SELECT", "Share", "button"),
        Control("options", "BTN_START", "Options", "button"),
        Control("ps", "BTN_MODE", "PS", "button"),
        Control("l3", "BTN_THUMBL", "L3 (left stick pressed)", "button"),
        Control("r3", "BTN_THUMBR", "R3 (right stick pressed)", "button"),
    ),
    default_profile={
        "match": {"input": "evdev", "usb_ids": list(_DS4_USB)},
        "long_press_s": 1.5,
        # Enabled per profile, in the Core.
        "rumble": {"camera_error": False, "preset_store": False, "preset_recall": False},
        "axes": {
            "ABS_X": {"action": "pan", **_STICK},
            "ABS_Y": {"action": "tilt", **_STICK, "invert": True},
            "ABS_RY": {"action": "zoom", "deadzone": 0.15, "curve": 1.0, "invert": True},
            "ABS_Z": {"action": "focus", **_TRIGGER, "direction": -1},  # L2: near
            "ABS_RZ": {"action": "focus", **_TRIGGER, "direction": 1},  # R2: far
            "ABS_HAT0X": {"action": "select_source"},  # D-pad left/right: previous/next
        },
        "buttons": {
            "BTN_SOUTH": {"action": "preset", "number": 1},  # cross
            "BTN_EAST": {"action": "preset", "number": 2},  # circle
            "BTN_WEST": {"action": "preset", "number": 3},  # square
            "BTN_NORTH": {"action": "preset", "number": 4},  # triangle
            "BTN_TL": {"action": "select_source", "target": "previous"},
            "BTN_TR": {"action": "select_source", "target": "next"},
            "BTN_THUMBR": {"action": "autofocus", "on": True},
            "BTN_THUMBL": {"action": "autofocus", "on": False},
        },
    },
)

# By id, sorted.
INPUT_DRIVERS: dict[str, InputDriverInfo] = {DS4.id: DS4}


def input_driver(driver_id: str) -> InputDriverInfo:
    try:
        return INPUT_DRIVERS[driver_id]
    except KeyError:
        raise UnknownInputDriver(driver_id) from None


def model_for_usb(usb_id: str) -> InputDriverInfo | None:
    """Known input driver of a device, from its "vendor:product" USB id."""
    return next((d for d in INPUT_DRIVERS.values() if usb_id in d.usb_ids), None)


def input_catalog() -> list[dict[str, Any]]:
    """Every input driver of the release, in JSON form, sorted by id."""
    return [d.as_dict() for d in INPUT_DRIVERS.values()]
