"""Built-in input profiles, used until the Core sends its own (ADR 0016).

Values from the tests of 2026-11-28 (docs/mesures/2026-11-28-ds4-pi.md and
2026-11-28-ue150-pilotage.md): sticks up give -1 (tilt and zoom inverted),
a stick released slowly can rest up to 0.15 (dead zone 0.15), slow zoom
speeds barely move an AW-UE150 (linear zoom), its focus reaches the end stop
quickly (focus limited to 0.4). No stop button by default (the "stop"
action stays available to profiles).

Sensitivity is set per axis in the profile: max_speed and curve.
`osmiracam-ptz profile > p.json` prints this profile to start from.
"""

from typing import Any

from osmiracam_agent.control.mapping import Profile

STICK = {"deadzone": 0.15, "curve": 2.0}
TRIGGER = {"range": "trigger", "deadzone": 0.05, "max_speed": 0.4}

DS4_DEFAULT: dict[str, Any] = {
    "id": "ds4-default",
    "label": "DualShock 4 (default)",
    "match": {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]},
    "long_press_s": 1.5,
    # Enabled per profile, in the Core.
    "rumble": {"camera_error": False, "preset_store": False, "preset_recall": False},
    "axes": {
        "ABS_X": {"action": "pan", **STICK},
        "ABS_Y": {"action": "tilt", **STICK, "invert": True},
        "ABS_RY": {"action": "zoom", "deadzone": 0.15, "curve": 1.0, "invert": True},
        "ABS_Z": {"action": "focus", **TRIGGER, "direction": -1},  # L2: near
        "ABS_RZ": {"action": "focus", **TRIGGER, "direction": 1},  # R2: far
        "ABS_HAT0X": {"action": "select_source"},  # D-pad left/right: previous/next
    },
    "buttons": {
        "BTN_SOUTH": {"action": "preset", "number": 1},  # cross
        "BTN_EAST": {"action": "preset", "number": 2},  # circle
        "BTN_WEST": {"action": "preset", "number": 3},  # square
        "BTN_NORTH": {"action": "preset", "number": 4},  # triangle
        "BTN_TL": {"action": "select_source", "target": "previous"},
        "BTN_TR": {"action": "select_source", "target": "next"},
        "BTN_THUMBR": {"action": "autofocus", "on": True},
        "BTN_THUMBL": {"action": "autofocus", "on": False},
    },
}


def builtin() -> list[Profile]:
    return [Profile.from_dict(DS4_DEFAULT)]
