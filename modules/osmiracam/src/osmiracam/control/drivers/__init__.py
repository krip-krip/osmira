"""Registry of the camera drivers.

Each module of this folder is imported automatically: adding a driver is
describing it in osmira_drivers (ADR 0024) and adding a file here with a
class of the same name decorated by @register. The catalogue of what this
module can drive is still announced to the Core, which flags a node that
lacks a driver of the release (another version).
"""

import importlib
import pkgutil
from typing import Any, TypeVar

from osmira_drivers import camera_driver

from osmiracam.control.drivers.base import CameraDriver, ControlParams

_DRIVERS: dict[str, type[CameraDriver]] = {}
D = TypeVar("D", bound=type[CameraDriver])


class UnknownDriver(Exception):
    """No driver of that name in this module (node of another version?)."""


def register(cls: D) -> D:
    """Class decorator: make a driver available under its `name`."""
    existing = _DRIVERS.get(cls.name)
    if existing is not None and existing is not cls:
        raise ValueError(f"driver name {cls.name!r} already used by {existing.__qualname__}")
    _DRIVERS[cls.name] = cls
    return cls


def driver_class(name: str) -> type[CameraDriver]:
    try:
        return _DRIVERS[name]
    except KeyError:
        raise UnknownDriver(name) from None


def create(params: ControlParams) -> CameraDriver:
    """New, not yet started driver for one camera, found by name."""
    return driver_class(params.driver)(params)


def catalog() -> list[dict[str, Any]]:
    """What this agent can drive, as sent to the Core."""
    return [camera_driver(name).as_dict() for name in sorted(_DRIVERS)]


for _module in pkgutil.iter_modules(__path__):
    if _module.name != "base":
        importlib.import_module(f"{__name__}.{_module.name}")
