"""Sony DualShock 4 (PS4), over USB.

Codes as given by the Linux kernel driver (hid-playstation, hid-sony
before it). To be confirmed with a real gamepad: `osmiracam-ptz monitor`.
The touchpad and the motion sensors are separate devices, not used.
"""

from osmiracam_agent.control.controllers import Control, GamepadModel

DS4 = GamepadModel(
    id="ds4",
    label="Sony DualShock 4",
    usb_ids=("054c:05c4", "054c:09cc"),  # first and second generation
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
        Control("triangle", "BTN_NORTH", "Triangle △", "button"),
        Control("square", "BTN_WEST", "Square □", "button"),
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
)
