"""Finds the module adapters installed next to the agent.

A module declares its adapter in its pyproject.toml:

    [project.entry-points."osmira.adapters"]
    osmiracam = "osmiracam.adapter:OsmiraCamAdapter"

Installing the module is enough: the agent imports nothing by name.
"""

import logging
from importlib.metadata import EntryPoint, entry_points

from osmira_agent.adapter import AdapterClass

log = logging.getLogger(__name__)

GROUP = "osmira.adapters"


def discover(points: list[EntryPoint] | None = None) -> dict[str, AdapterClass]:
    """{module name: adapter class}. An adapter that fails to load is logged
    and left out: the other modules still run."""
    found: dict[str, AdapterClass] = {}
    for point in points if points is not None else list(entry_points(group=GROUP)):
        try:
            adapter = point.load()
        except Exception:
            log.exception("cannot load the adapter of module %s (%s)", point.name, point.value)
            continue
        found[point.name] = adapter
    return found
