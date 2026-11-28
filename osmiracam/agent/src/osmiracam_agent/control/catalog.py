"""What this agent can do, announced to the Core in every status (ADR 0015).

The Core keeps the last catalog of each station and offers the drivers in the
camera form: adding a driver to the agent is enough for the Core to know it.
"""

from typing import Any

from osmiracam_agent.control import controllers, drivers, inputs


def build_catalog() -> dict[str, Any]:
    """Camera drivers, input types and gamepad models of this agent."""
    return {
        "drivers": drivers.catalog(),
        "inputs": inputs.catalog(),
        "gamepads": controllers.catalog(),
    }
