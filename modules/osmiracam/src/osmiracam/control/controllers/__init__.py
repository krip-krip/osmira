"""Gamepad models: the input drivers of the release (osmira_drivers, ADR 0024).

Used to name controls in the tools and announced to the Core in the catalog.
A gamepad without a model still works with a profile written by code; a
model only adds names (and the drawing, in the Core).
"""

from typing import Any

from osmira_drivers import INPUT_DRIVERS, Control, model_for_usb
from osmira_drivers import InputDriverInfo as GamepadModel

__all__ = ["Control", "GamepadModel", "catalog", "model_for"]


def model_for(usb_id: str) -> GamepadModel | None:
    """Known model of a gamepad, from its "vendor:product" USB id."""
    return model_for_usb(usb_id)


def catalog() -> list[dict[str, Any]]:
    """Known gamepad models, as sent to the Core."""
    return [m.as_dict() for m in INPUT_DRIVERS.values()]
