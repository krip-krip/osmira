"""Gamepad models: the input drivers of the release, and their drawing.

The models (controls with their evdev codes, default profile) come from
osmira_drivers (ADR 0024), shared with the modules. Only the drawing used by
the profile editor (ADR 0016) lives here: one SVG per model, one element per
control (data-code="ABS_X").
"""

from pathlib import Path

from osmira_drivers import INPUT_DRIVERS, Control
from osmira_drivers import InputDriverInfo as GamepadModel

__all__ = ["Control", "GamepadModel", "drawing", "get_model", "models"]

HERE = Path(__file__).parent


def models() -> dict[str, GamepadModel]:
    return dict(INPUT_DRIVERS)


def get_model(model_id: str) -> GamepadModel | None:
    return INPUT_DRIVERS.get(model_id)


def drawing(model_id: str) -> str:
    """SVG drawing of a gamepad model ("ds4" → ds4.svg)."""
    return (HERE / f"{model_id}.svg").read_text(encoding="utf-8")
