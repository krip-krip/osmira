"""Gamepad models: the controls of each model, with their evdev codes.

Used to name controls in the tools and, sent to the Core, to draw the
gamepad on the mapping page. A gamepad without a model still works with a
profile written by code; a model only adds names and the drawing.
"""

from dataclasses import asdict, dataclass
from typing import Any, Literal

ControlKind = Literal["stick", "trigger", "button", "dpad"]


@dataclass(frozen=True)
class Control:
    id: str  # stable name used by the Core's drawing, e.g. "left_stick_x"
    code: str  # evdev code, e.g. "ABS_X"
    label: str
    kind: ControlKind


@dataclass(frozen=True)
class GamepadModel:
    id: str
    label: str
    usb_ids: tuple[str, ...]  # "054c:09cc"
    controls: tuple[Control, ...]

    def control(self, code: str) -> Control | None:
        return next((c for c in self.controls if c.code == code), None)


def _models() -> tuple[GamepadModel, ...]:
    from osmiracam_agent.control.controllers.ds4 import DS4

    return (DS4,)


def model_for(usb_id: str) -> GamepadModel | None:
    """Known model of a gamepad, from its "vendor:product" USB id."""
    return next((m for m in _models() if usb_id in m.usb_ids), None)


def catalog() -> list[dict[str, Any]]:
    """Known gamepad models, as sent to the Core."""
    return [asdict(m) for m in _models()]
