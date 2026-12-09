"""The drivers of this Osmira release, described once for everyone (ADR 0024).

The Core and the modules run the same version: this package says which
drivers exist. Camera drivers (camera.py): what they can do, their options,
the models they were tested with. Input drivers (inputs.py): the input
devices, their controls and default profile. It holds no hardware code: that
is in the module (OsmiraCam), and a test there checks each camera driver
has its code and the other way round. The Core reads everything from here,
even with no agent connected.
"""

from osmira_drivers.camera import (
    CAMERA_DRIVERS,
    CameraDriverInfo,
    Capabilities,
    OptionSpec,
    UnknownDriver,
    camera_catalog,
    camera_driver,
)
from osmira_drivers.inputs import (
    INPUT_DRIVERS,
    Control,
    InputDriverInfo,
    UnknownInputDriver,
    input_catalog,
    input_driver,
    model_for_usb,
)

__all__ = [
    "CAMERA_DRIVERS",
    "CameraDriverInfo",
    "Capabilities",
    "Control",
    "INPUT_DRIVERS",
    "InputDriverInfo",
    "OptionSpec",
    "UnknownDriver",
    "UnknownInputDriver",
    "camera_catalog",
    "camera_driver",
    "input_catalog",
    "input_driver",
    "model_for_usb",
]
