"""Registry of the camera drivers.

Each module of this folder is imported automatically: adding a driver is
adding a file with a class decorated by @register, nothing else. The
catalogue (names, labels, capabilities, options) is announced to the Core,
which offers the drivers in a list (ADR 0015).
"""

import importlib
import pkgutil
from dataclasses import asdict
from typing import Any, TypeVar

from osmiracam_agent.control.drivers.base import CameraDriver, ControlParams

_DRIVERS: dict[str, type[CameraDriver]] = {}
D = TypeVar("D", bound=type[CameraDriver])


class UnknownDriver(Exception):
    """No driver of that name in this agent (agent older than the Core's setting?)."""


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
    """New, not yet started driver for one camera: the declarative engine when
    the Core sent a definition (ADR 0018), else the built-in driver of that name."""
    if params.definition is not None:
        from osmiracam_agent.control.drivers.declarative import DeclarativeDriver

        return DeclarativeDriver(params)
    return driver_class(params.driver)(params)


def catalog() -> list[dict[str, Any]]:
    """What this agent can drive, as sent to the Core."""
    return [
        {
            "name": cls.name,
            "label": cls.label,
            "capabilities": asdict(cls.capabilities),
            "options": [asdict(option) for option in cls.options],
        }
        for cls in sorted(_DRIVERS.values(), key=lambda c: c.name)
    ]


for _module in pkgutil.iter_modules(__path__):
    if _module.name not in ("base", "definition", "declarative"):
        importlib.import_module(f"{__name__}.{_module.name}")
