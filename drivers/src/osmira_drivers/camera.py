"""Camera drivers of the release: name, label, capabilities and options.

Adding a brand: describe its driver here, then write its code in the module
(osmiracam.control.drivers), registered under the same name.
"""

from dataclasses import asdict, dataclass
from typing import Any, Literal


class UnknownDriver(KeyError):
    """No camera driver of that name in this release."""


@dataclass(frozen=True)
class Capabilities:
    pan_tilt: bool = False
    zoom: bool = False
    focus: bool = False
    autofocus: bool = False
    presets: int = 0  # number of presets, 0 = none


@dataclass(frozen=True)
class OptionSpec:
    """One driver-specific setting, stored in control.options in the Core."""

    name: str
    type: Literal["int", "float", "bool", "str", "choice"]
    label: str
    default: object = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CameraDriverInfo:
    name: str  # value of control.driver, e.g. "panasonic_aw"
    label: str  # shown in the Core
    capabilities: Capabilities
    options: tuple[OptionSpec, ...] = ()
    # Models and firmware the driver was checked on (docs/drivers/).
    tested_with: tuple[str, ...] = ()
    # For tests and demonstrations only: never offered in the Core's interface.
    test_only: bool = False

    def as_dict(self) -> dict[str, Any]:
        """JSON form, as in the Core's API and the nodes' catalogs."""
        return {
            "name": self.name,
            "label": self.label,
            "capabilities": asdict(self.capabilities),
            "options": [asdict(option) for option in self.options],
            "tested_with": list(self.tested_with),
            "test_only": self.test_only,
        }


_MIN_INTERVAL = OptionSpec(
    "min_interval_ms", "int", "Minimum gap between commands (ms)", default=40
)
_TIMEOUT = OptionSpec("timeout_ms", "int", "Answer timeout (ms)", default=1000)
_AUTH = OptionSpec(
    "auth",
    "choice",
    "Authentication (when a username is set)",
    default="digest",
    choices=("digest", "basic"),
)
_FULL = Capabilities(pan_tilt=True, zoom=True, focus=True, autofocus=True, presets=100)

_DRIVERS = (
    CameraDriverInfo(
        name="canon_wvhttp",
        label="Canon CR-N (WebView HTTP)",
        capabilities=_FULL,
        options=(
            _MIN_INTERVAL,
            _TIMEOUT,
            _AUTH,
            OptionSpec(
                "pan_tilt_max_speed",
                "int",
                "Pan/tilt speed at full stick (1/100 degree per second, 20 to 10000)",
                default=10000,
            ),
        ),
        tested_with=("Canon CR-N300 (firmware 1.1.1)",),
    ),
    CameraDriverInfo(
        name="fake",
        label="Fake camera (tests)",
        capabilities=_FULL,
        options=(OptionSpec("fail", "int", "Commands to refuse first", default=0),),
        test_only=True,
    ),
    CameraDriverInfo(
        name="panasonic_aw",
        label="Panasonic AW (HTTP)",
        capabilities=_FULL,
        options=(_MIN_INTERVAL, _TIMEOUT, _AUTH),
        tested_with=("Panasonic AW-UE150 (firmware 3.20)",),
    ),
    CameraDriverInfo(
        name="sony_cgi",
        label="Sony FR7 (HTTP CGI)",
        capabilities=_FULL,
        options=(
            _MIN_INTERVAL,
            _TIMEOUT,
            _AUTH,
            OptionSpec(
                "pan_tilt_max_speed",
                "choice",
                "Highest pan/tilt speed (auto: read from the camera's speed step)",
                default="auto",
                choices=("auto", "24", "50"),
            ),
            OptionSpec("preset_speed", "int", "Preset recall speed (1 to 25)", default=25),
            OptionSpec(
                "focus_max_step",
                "int",
                "Focus step at full speed (AbsoluteFocus units, range 0 to 65535)",
                default=5120,
            ),
        ),
        tested_with=("Sony ILME-FR7 (firmware 4.00)",),
    ),
)

# By name, sorted.
CAMERA_DRIVERS: dict[str, CameraDriverInfo] = {d.name: d for d in _DRIVERS}


def camera_driver(name: str) -> CameraDriverInfo:
    try:
        return CAMERA_DRIVERS[name]
    except KeyError:
        raise UnknownDriver(name) from None


def camera_catalog() -> list[dict[str, Any]]:
    """Every camera driver of the release, in JSON form, sorted by name."""
    return [d.as_dict() for d in CAMERA_DRIVERS.values()]
