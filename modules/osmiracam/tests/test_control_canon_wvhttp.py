"""Canon WebView driver against a fake CR-N300 answering like the real one."""

import asyncio
import base64

import httpx2
import pytest

from osmiracam.control import drivers
from osmiracam.control.actions import Axis
from osmiracam.control.controller import Controller
from osmiracam.control.drivers.base import CameraError, ControlParams
from osmiracam.control.drivers.canon_wvhttp import CanonWvhttp, pan_tilt_params, speed

pytestmark = pytest.mark.anyio

HOST = "192.168.100.1"
ERROR = "--- WebView Livescope Http Server Error ---\n"
# Values each parameter accepts (checked on a CR-N300, firmware 1.1.1).
VALUES = {
    "pan": {"left", "right", "stop"},
    "tilt": {"up", "down", "stop"},
    "zoom": {"tele", "wide", "stop"},
    "focus": {"auto", "manual"},
    "focus.action": {"near", "far", "stop", "one_shot"},
}
RANGES = {"pan.speed.dir": (20, 10000), "tilt.speed.dir": (20, 10000), "zoom.speed.dir": (0, 15)}
RANGES |= {"focus.speed": (0, 2), "p": (1, 100)}


class FakeCanon:
    """Handler for httpx2.MockTransport: records commands, answers like the camera."""

    def __init__(self) -> None:
        self.commands: list[dict[str, str]] = []
        self.requests: list[httpx2.Request] = []
        self.credentials: tuple[str, str] | None = None  # require Basic auth
        self.hang = False

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.hang:
            raise httpx2.ReadTimeout("no answer", request=request)
        if self.credentials is not None:
            expected = "Basic " + base64.b64encode(":".join(self.credentials).encode()).decode()
            if request.headers.get("authorization") != expected:
                return httpx2.Response(401)
        if request.url.path != "/-wvhttp-01-/control.cgi":
            return httpx2.Response(404)
        params = dict(request.url.params)
        for name, value in params.items():
            if name in VALUES and value not in VALUES[name]:
                body = f"{ERROR}Invalid Parameter Value\nparameter={name}\nvalue={value}\n"
                return httpx2.Response(200, text=body)
            if name in RANGES:
                low, high = RANGES[name]
                if not value.isdigit() or not low <= int(value) <= high:
                    return httpx2.Response(200, text=f"{ERROR}Invalid Parameter Value\n")
            if name not in VALUES and name not in RANGES:
                return httpx2.Response(200, text=f"{ERROR}Parameter Missing\n1 parameter(s)\n")
        self.commands.append(params)
        return httpx2.Response(200, text="".join(f"c.1.{k}:={v}\n" for k, v in params.items()))


@pytest.fixture
def canon():
    return FakeCanon()


def make(canon: FakeCanon, **params: object) -> CanonWvhttp:
    params.setdefault("host", HOST)
    params.setdefault("options", {"min_interval_ms": 5})
    driver = CanonWvhttp(
        ControlParams(driver="canon_wvhttp", **params),  # type: ignore[arg-type]
        transport=httpx2.MockTransport(canon),
    )
    driver.retry_s = 0.01  # type: ignore[misc]
    return driver


@pytest.fixture
async def camera(canon):
    driver = make(canon)
    driver.start()
    yield driver
    canon.hang = False
    await driver.close(timeout=1)


@pytest.mark.parametrize(
    ("value", "maximum", "minimum", "result"),
    [(0, 15, 0, 0), (0.5, 15, 0, 8), (-1, 15, 0, 15), (3, 2, 0, 2), (0.001, 10000, 20, 20)],
)
def test_speed(value, maximum, minimum, result):
    assert speed(value, maximum, minimum) == result


@pytest.mark.parametrize(
    ("pan", "tilt", "params"),
    [
        (0, 0, {"pan": "stop", "tilt": "stop"}),
        (1, 0, {"pan": "right", "pan.speed.dir": "10000", "tilt": "stop"}),
        (0, -0.5, {"pan": "stop", "tilt": "down", "tilt.speed.dir": "5000"}),
        (
            -0.2,
            0.4,
            {"pan": "left", "pan.speed.dir": "2000", "tilt": "up", "tilt.speed.dir": "4000"},
        ),
    ],
)
def test_pan_tilt_params(pan, tilt, params):
    assert pan_tilt_params(pan, tilt, 10000) == params


async def test_pan_tilt_zoom_focus(camera, canon):
    camera.set_speeds({Axis.PAN: -1.0, Axis.TILT: 0.5})
    await camera.flush(1)
    camera.set_speeds({Axis.ZOOM: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.ZOOM: -0.5})
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: -1.0})  # near
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)

    assert canon.commands == [
        {"pan": "left", "pan.speed.dir": "10000", "tilt": "up", "tilt.speed.dir": "5000"},
        {"zoom": "tele", "zoom.speed.dir": "15"},
        {"zoom": "wide", "zoom.speed.dir": "8"},
        {"focus.action": "near", "focus.speed": "2"},
        {"focus.action": "stop"},
    ]
    assert camera.error_count == 0


async def test_request_url(camera, canon):
    camera.set_speeds({Axis.PAN: 0.5})
    await camera.flush(1)

    assert str(canon.requests[-1].url) == (
        f"http://{HOST}/-wvhttp-01-/control.cgi?pan=right&pan.speed.dir=5000&tilt=stop"
    )


async def test_stop_is_one_request_for_every_axis(camera, canon):
    camera.set_speeds({Axis.PAN: 1.0, Axis.ZOOM: 1.0})
    await camera.flush(1)
    assert await camera.stop(1)

    assert canon.commands[-1] == {
        "pan": "stop",
        "tilt": "stop",
        "zoom": "stop",
        "focus.action": "stop",
    }


async def test_max_speed_option(canon):
    driver = make(canon, options={"min_interval_ms": 5, "pan_tilt_max_speed": 3000})
    driver.start()
    driver.set_speeds({Axis.PAN: 1.0, Axis.TILT: 0.5})
    await driver.flush(1)
    await driver.close(1)

    assert canon.commands[0]["pan.speed.dir"] == "3000"
    assert canon.commands[0]["tilt.speed.dir"] == "1500"


@pytest.mark.parametrize(("wanted", "used"), [(5, 20), (99999, 10000)])
def test_max_speed_option_kept_in_range(canon, wanted, used):
    driver = make(canon, options={"pan_tilt_max_speed": wanted})

    assert driver.pan_tilt_max == used


async def test_presets_and_autofocus(camera, canon):
    camera.preset_recall(1)
    camera.autofocus(False)
    camera.autofocus(True)
    await camera.flush(1)

    assert canon.commands == [{"p": "1"}, {"focus": "manual"}, {"focus": "auto"}]


async def test_preset_store_is_not_supported(camera, canon):
    camera.preset_store(5)
    await camera.flush(1)

    assert canon.commands == []
    assert camera.last_error == "storing a preset is not supported by this driver"


@pytest.mark.parametrize("number", [0, 101])
async def test_preset_out_of_range(camera, canon, number):
    camera.preset_recall(number)
    await camera.flush(1)

    assert canon.commands == []
    assert camera.last_error == f"preset {number} out of range (1 to 100)"


async def test_refusal_comes_with_status_200(canon):
    driver = make(canon)
    with pytest.raises(CameraError, match=r"refused by the camera \(Invalid Parameter Value\)"):
        await driver._control({"pan": "sideways"})
    await driver._http.aclose()


async def test_timeout_then_stop_retried(camera, canon):
    canon.hang = True
    camera.request_stop()
    await asyncio.sleep(0.1)
    assert camera.last_error is not None and camera.last_error.endswith("no answer (timeout)")

    canon.hang = False
    assert await camera.stop(1)
    assert camera.last_error is None


async def test_authentication(canon):
    canon.credentials = ("admin", "secret")
    good = make(canon, username="admin", password="secret", options={"auth": "basic"})
    bad = make(canon, username="admin", password="wrong", options={"auth": "basic"})

    await good._control({"pan": "stop"})
    with pytest.raises(CameraError, match="authentication refused"):
        await bad._control({"pan": "stop"})
    for driver in (good, bad):
        await driver._http.aclose()


async def test_port_in_url(canon):
    driver = make(canon, port=8080)
    driver.start()
    driver.set_speeds({Axis.ZOOM: 0.5})
    await driver.flush(1)
    await driver.close(1)

    assert canon.requests[0].url.port == 8080


def test_host_is_required(canon):
    with pytest.raises(ValueError, match="host"):
        make(canon, host=None)


async def test_controller_skips_a_camera_without_host():
    ctl = Controller()
    await ctl.set_cameras({"cam1": ControlParams(driver="canon_wvhttp")})

    assert ctl.driver("cam1") is None


def test_in_the_catalog():
    entry = next(d for d in drivers.catalog() if d["name"] == "canon_wvhttp")

    assert entry["label"] == "Canon CR-N (WebView HTTP)"
    assert entry["capabilities"] == {
        "pan_tilt": True,
        "zoom": True,
        "focus": True,
        "autofocus": True,
        "presets": 100,
    }
    assert [o["name"] for o in entry["options"]] == [
        "min_interval_ms",
        "timeout_ms",
        "auth",
        "pan_tilt_max_speed",
    ]
