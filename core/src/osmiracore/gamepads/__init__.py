"""Gamepad models known to the Core: their controls and their drawing.

Used by the profile editor (ADR 0016): the drawing (SVG, one element per
control, data-code="ABS_X") and the list of controls with their evdev codes.
The codes are the ones of the agent (modules/osmiracam/src/osmiracam/control/controllers/),
confirmed on the bench (docs/mesures/2026-11-28-ds4-pi.md). The agents
also report their gamepad models in their catalog (services.catalog); the
editor could take the controls from there later, the drawing stays here.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

ControlKind = Literal["stick", "trigger", "button", "dpad"]
HERE = Path(__file__).parent


@dataclass(frozen=True)
class Control:
    id: str  # "left_stick_x"
    code: str  # evdev code, "ABS_X"
    label: str
    kind: ControlKind

    @property
    def is_axis(self) -> bool:
        return self.code.startswith("ABS_")


@dataclass(frozen=True)
class GamepadModel:
    id: str
    label: str
    usb_ids: tuple[str, ...]
    controls: tuple[Control, ...]
    default_profile: dict[str, Any]
    drawing: str  # SVG file name in this folder

    def control(self, code: str) -> Control | None:
        return next((c for c in self.controls if c.code == code), None)

    def svg(self) -> str:
        return (HERE / self.drawing).read_text(encoding="utf-8")


def models() -> dict[str, GamepadModel]:
    from osmiracore.gamepads.ds4 import DS4

    return {DS4.id: DS4}


def get_model(model_id: str) -> GamepadModel | None:
    return models().get(model_id)
