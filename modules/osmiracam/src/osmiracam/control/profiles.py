"""Built-in input profiles, used until the Core sends its own (ADR 0016).

The DS4 default profile is described with its input driver in osmira_drivers
(values from the tests of 2026-11-28, docs/mesures/2026-11-28-ds4-pi.md and
2026-11-28-ue150-pilotage.md): sticks up give -1 (tilt and zoom inverted),
a stick released slowly can rest up to 0.15 (dead zone 0.15), slow zoom
speeds barely move an AW-UE150 (linear zoom), its focus reaches the end stop
quickly (focus limited to 0.4). No stop button by default (the "stop"
action stays available to profiles).

Sensitivity is set per axis in the profile: max_speed and curve.
`osmiracam-ptz profile > p.json` prints this profile to start from.
"""

import copy
from typing import Any

from osmira_drivers import input_driver

from osmiracam.control.mapping import Profile

# Default profile of the DS4, from the release (osmira_drivers, ADR 0024).
DS4_DEFAULT: dict[str, Any] = {
    "id": "ds4-default",
    "label": "DualShock 4 (default)",
    **copy.deepcopy(input_driver("ds4").default_profile),
}


def builtin() -> list[Profile]:
    return [Profile.from_dict(DS4_DEFAULT)]
