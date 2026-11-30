"""The contract between the agent and the modules it runs (ADR 0019).

The agent knows no module: it finds their adapters through Python entry
points (group "osmira.adapters", see discovery.py) and only calls the
methods below. A module depends on this package, never the reverse.

Life of an instance, as the agent drives it:
1. ``Adapter(context, settings)``: settings = the module's table of agent.toml;
2. ``apply_config(config)`` with the first configuration from the Core (or
   the one kept locally when the Core is unreachable);
3. ``start()``;
4. then, in any order: ``apply_config`` (new version), ``handle_event``
   (select, tally, umd, state...), ``status`` (every heartbeat);
5. ``stop()``: must leave a safe state (OsmiraCam: stop the cameras first).
An exception in any call marks the instance as failed: the agent stops it
and starts a new adapter later, without touching the other instances.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Protocol

from osmira_agent.core_client import CoreEvent as Event

__all__ = ["AdapterClass", "Event", "InstanceContext", "ModuleAdapter"]


@dataclass(frozen=True)
class InstanceContext:
    """What the agent gives an instance."""

    instance_id: str
    # The instance's own folder (state/<instance_id>/), created by the agent.
    state_dir: Path
    # Folder of agent.toml: relative paths in the module settings start there.
    settings_dir: Path
    # Send the status to the Core now (after a switch, so the matrix sees it).
    report_now: Callable[[], None]
    # Tell the Core which source an output shows after a local switch (the
    # gamepad). The agent keeps it and sends it again while the Core is
    # unreachable; meanwhile it ignores the Core's own choice for that output.
    send_selection: Callable[[int, str], Awaitable[None]]


class ModuleAdapter(Protocol):
    """Implemented by each module's adapter class."""

    module: ClassVar[str]  # the module name used in the Core's configuration
    version: ClassVar[str]
    # Processes whose CPU and memory the node reports: {report key: process name}.
    processes: ClassVar[dict[str, str]]

    def __init__(self, context: InstanceContext, settings: dict[str, Any]) -> None: ...

    @staticmethod
    def catalog() -> dict[str, Any]:
        """What this module can do on this node (drivers, input types...)."""
        ...

    async def apply_config(self, config: dict[str, Any]) -> None: ...
    async def start(self) -> None: ...
    async def handle_event(self, event: Event) -> None: ...
    async def status(self) -> dict[str, Any]: ...
    async def stop(self) -> None: ...


AdapterClass = type[ModuleAdapter]
