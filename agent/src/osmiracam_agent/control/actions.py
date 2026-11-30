"""Generic actions, the only language between mapping and controller.

Speeds are normalised to -1..1 whatever the camera brand: the driver converts
them to its protocol. One axis per Speed action, so that several devices can
be merged axis by axis (the last command wins on each axis).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


class Axis(StrEnum):
    PAN = "pan"  # negative = left, positive = right
    TILT = "tilt"  # negative = down, positive = up
    ZOOM = "zoom"  # negative = wide, positive = tele
    FOCUS = "focus"  # negative = near, positive = far


def clamp(value: float) -> float:
    """Bound a speed to -1..1."""
    return max(-1.0, min(1.0, float(value)))


@dataclass(frozen=True)
class Speed:
    """Move one axis at a speed; 0 stops that axis."""

    axis: Axis
    value: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", clamp(self.value))


@dataclass(frozen=True)
class PresetRecall:
    number: int


@dataclass(frozen=True)
class PresetStore:
    number: int


@dataclass(frozen=True)
class AutoFocus:
    on: bool


@dataclass(frozen=True)
class SelectSource:
    """Switch the shown (and controlled) source: previous, next or a position."""

    target: Literal["previous", "next"] | int


@dataclass(frozen=True)
class Stop:
    """Stop every axis of the controlled camera."""


Action = Speed | PresetRecall | PresetStore | AutoFocus | SelectSource | Stop
