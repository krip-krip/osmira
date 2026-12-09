"""What this module can do, announced to the Core in every status (ADR 0015).

The Core knows the drivers of the release by itself (osmira_drivers, ADR
0024); it keeps the last catalog of each node to flag a node that lacks one
(a node of another version).
"""

from typing import Any

from osmiracam.control import controllers, drivers, inputs


def build_catalog() -> dict[str, Any]:
    """Camera drivers, input types and gamepad models of this module."""
    return {
        "drivers": drivers.catalog(),
        "inputs": inputs.catalog(),
        "gamepads": controllers.catalog(),
    }
