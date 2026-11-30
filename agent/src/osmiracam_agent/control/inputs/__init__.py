"""Registry of the input modules (one per family of devices, ADR 0015).

Each module of this folder is imported automatically, like the camera
drivers: adding a family of devices is adding a file.
"""

import importlib
import pkgutil
from typing import Any, TypeVar

from osmiracam_agent.control.inputs.base import InputModule

_MODULES: dict[str, type[InputModule]] = {}
M = TypeVar("M", bound=type[InputModule])


class UnknownInput(Exception):
    """No input module of that name in this agent."""


def register(cls: M) -> M:
    """Class decorator: make an input module available under its `name`."""
    existing = _MODULES.get(cls.name)
    if existing is not None and existing is not cls:
        raise ValueError(f"input name {cls.name!r} already used by {existing.__qualname__}")
    _MODULES[cls.name] = cls
    return cls


def input_class(name: str) -> type[InputModule]:
    try:
        return _MODULES[name]
    except KeyError:
        raise UnknownInput(name) from None


def catalog() -> list[dict[str, Any]]:
    """Input types this agent can read, as sent to the Core."""
    return [
        {"name": c.name, "label": c.label} for c in sorted(_MODULES.values(), key=lambda c: c.name)
    ]


for _module in pkgutil.iter_modules(__path__):
    if _module.name != "base":
        importlib.import_module(f"{__name__}.{_module.name}")
