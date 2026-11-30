"""Sony DualShock 4: controls and default profile.

Same codes as the agent (controllers/ds4.py) and same default profile as the
agent's built-in one (control/profiles.py), from the bench tests of
2026-11-28: sticks up = -1 (tilt and zoom inverted), dead zone 0.15, linear
zoom, focus limited to 0.4, D-pad left/right = previous/next source, no stop
button, no rumble.
"""

from osmiracore.gamepads import Control, GamepadModel

STICK = {"deadzone": 0.15, "curve": 2.0}
TRIGGER = {"range": "trigger", "deadzone": 0.05, "max_speed": 0.4}

DS4 = GamepadModel(
    id="ds4",
    label="Sony DualShock 4",
    usb_ids=("054c:05c4", "054c:09cc"),
    controls=(
        Control("left_stick_x", "ABS_X", "Left stick, left/right", "stick"),
        Control("left_stick_y", "ABS_Y", "Left stick, up/down", "stick"),
        Control("right_stick_x", "ABS_RX", "Right stick, left/right", "stick"),
        Control("right_stick_y", "ABS_RY", "Right stick, up/down", "stick"),
        Control("l2_axis", "ABS_Z", "L2 (pressure)", "trigger"),
        Control("r2_axis", "ABS_RZ", "R2 (pressure)", "trigger"),
        Control("dpad_x", "ABS_HAT0X", "D-pad, left/right", "dpad"),
        Control("dpad_y", "ABS_HAT0Y", "D-pad, up/down", "dpad"),
        Control("cross", "BTN_SOUTH", "Cross ✕", "button"),
        Control("circle", "BTN_EAST", "Circle ○", "button"),
        Control("square", "BTN_WEST", "Square □", "button"),
        Control("triangle", "BTN_NORTH", "Triangle △", "button"),
        Control("l1", "BTN_TL", "L1", "button"),
        Control("r1", "BTN_TR", "R1", "button"),
        Control("l2", "BTN_TL2", "L2 (pressed)", "button"),
        Control("r2", "BTN_TR2", "R2 (pressed)", "button"),
        Control("share", "BTN_SELECT", "Share", "button"),
        Control("options", "BTN_START", "Options", "button"),
        Control("ps", "BTN_MODE", "PS", "button"),
        Control("l3", "BTN_THUMBL", "L3 (left stick pressed)", "button"),
        Control("r3", "BTN_THUMBR", "R3 (right stick pressed)", "button"),
    ),
    default_profile={
        "match": {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]},
        "long_press_s": 1.5,
        "rumble": {"camera_error": False, "preset_store": False, "preset_recall": False},
        "axes": {
            "ABS_X": {"action": "pan", **STICK},
            "ABS_Y": {"action": "tilt", **STICK, "invert": True},
            "ABS_RY": {"action": "zoom", "deadzone": 0.15, "curve": 1.0, "invert": True},
            "ABS_Z": {"action": "focus", **TRIGGER, "direction": -1},
            "ABS_RZ": {"action": "focus", **TRIGGER, "direction": 1},
            "ABS_HAT0X": {"action": "select_source"},
        },
        "buttons": {
            "BTN_SOUTH": {"action": "preset", "number": 1},
            "BTN_EAST": {"action": "preset", "number": 2},
            "BTN_WEST": {"action": "preset", "number": 3},
            "BTN_NORTH": {"action": "preset", "number": 4},
            "BTN_TL": {"action": "select_source", "target": "previous"},
            "BTN_TR": {"action": "select_source", "target": "next"},
            "BTN_THUMBR": {"action": "autofocus", "on": True},
            "BTN_THUMBL": {"action": "autofocus", "on": False},
        },
    },
    drawing="ds4.svg",
)
