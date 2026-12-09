"""The drivers of this Osmira release, described once for everyone (ADR 0024).

The Core and the modules run the same version: this package says which
drivers exist, what they can do and which options they take. It holds no
hardware code: the code of a camera driver is in its module (OsmiraCam), and
a test there checks that each description has its code and the other way
round. The Core reads the list from here, even with no agent connected.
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

__all__ = [
    "CAMERA_DRIVERS",
    "CameraDriverInfo",
    "Capabilities",
    "OptionSpec",
    "UnknownDriver",
    "camera_catalog",
    "camera_driver",
]
