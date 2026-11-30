"""Panasonic AW driver against a fake AW-UE150 answering like its manual."""

import asyncio
import base64

import httpx2
import pytest

from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import Axis
from osmiracam_agent.control.controller import Controller
from osmiracam_agent.control.drivers.base import CameraError, ControlParams
from osmiracam_agent.control.drivers.panasonic_aw import PanasonicAW, speed_code

pytestmark = pytest.mark.anyio

# Echo of each command, as in chapter 9 of the interface specification.
ECHO = {"#PTS": "pTS", "#Z": "zS", "#F": "fS", "#R": "s", "#M": "s", "#D1": "d1"}


class FakeUE150:
    """Handler for httpx2.MockTransport: records commands, answers like the camera."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.requests: list[httpx2.Request] = []
        self.standby = False  # answer eR2 (busy / standby)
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
        if request.url.path != "/cgi-bin/aw_ptz" or request.url.params.get("res") != "1":
            return httpx2.Response(404)
        command = request.url.params["cmd"]
        self.commands.append(command)
        prefix = next((p for p in sorted(ECHO, key=len, reverse=True) if command.startswith(p)), "")
        if not prefix:
            return httpx2.Response(200, text=f"eR1:{command[1:]}")
        if self.standby:
            return httpx2.Response(200, text=f"eR2:{command[1:]}")
        return httpx2.Response(200, text=ECHO[prefix] + command[len(prefix) :])


@pytest.fixture
def ue150():
    return FakeUE150()


def make(ue150: FakeUE150, **params: object) -> PanasonicAW:
    params.setdefault("host", "192.168.105.51")
    params.setdefault("options", {"min_interval_ms": 5})
    driver = PanasonicAW(
        ControlParams(driver="panasonic_aw", **params),  # type: ignore[arg-type]
        transport=httpx2.MockTransport(ue150),
    )
    driver.retry_s = 0.01  # type: ignore[misc]
    return driver


@pytest.fixture
async def camera(ue150):
    driver = make(ue150)
    driver.start()
    yield driver
    ue150.standby = ue150.hang = False
    await driver.close(timeout=1)


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (-1, "01"),
        (-0.5, "26"),
        (0, "50"),
        (0.01, "50"),
        (0.02, "51"),
        (0.5, "74"),
        (1, "99"),
        (5, "99"),
    ],
)
def test_speed_code(value, code):
    assert speed_code(value) == code


async def test_pan_tilt_zoom_focus(camera, ue150):
    camera.set_speeds({Axis.PAN: -1.0, Axis.TILT: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.ZOOM: 1.0, Axis.FOCUS: -1.0})
    await camera.flush(1)

    assert ue150.commands == ["#PTS0199", "#Z99", "#F01"]
    assert camera.error_count == 0


async def test_request_url(camera, ue150):
    camera.set_speeds({Axis.PAN: 0.5})
    await camera.flush(1)

    url = ue150.requests[0].url
    assert str(url).startswith("http://192.168.105.51/cgi-bin/aw_ptz?")  # port 80: implicit
    assert "cmd=%23PTS7450" in str(url) and "res=1" in str(url)


async def test_port_option(ue150):
    driver = make(ue150, port=8080)
    driver.start()
    driver.set_speeds({Axis.TILT: 0.5})
    await driver.flush(1)
    await driver.close(1)

    assert ue150.requests[0].url.port == 8080


async def test_presets_and_autofocus(camera, ue150):
    camera.preset_recall(1)
    camera.preset_store(100)
    camera.autofocus(True)
    camera.autofocus(False)
    await camera.flush(1)

    assert ue150.commands == ["#R00", "#M99", "#D11", "#D10"]


@pytest.mark.parametrize("number", [0, 101])
async def test_preset_out_of_range(camera, ue150, number):
    camera.preset_recall(number)
    await camera.flush(1)

    assert ue150.commands == []
    assert camera.last_error == f"preset {number} out of range (1 to 100)"


async def test_stop_sends_every_axis(camera, ue150):
    assert await camera.stop(1)

    assert ue150.commands == ["#PTS5050", "#Z50", "#F50"]


async def test_standby_error_then_stop_retried(camera, ue150):
    ue150.standby = True
    camera.request_stop()
    await asyncio.sleep(0.1)
    assert camera.last_error == "#PTS5050: camera busy or in standby (eR2:PTS5050)"

    ue150.standby = False
    assert await camera.stop(1)
    assert camera.last_error is None


async def test_unsupported_command():
    ue150 = FakeUE150()
    driver = make(ue150)
    with pytest.raises(CameraError, match="not supported"):
        await driver._command("#XX1")
    await driver._http.aclose()


async def test_timeout(camera, ue150):
    ue150.hang = True
    camera.set_speeds({Axis.PAN: 0.5})
    await asyncio.sleep(0.1)

    assert camera.last_error == "#PTS7450: no answer (timeout)"


async def test_authentication(ue150):
    ue150.credentials = ("ptz", "secret")
    good = make(ue150, username="ptz", password="secret", options={"auth": "basic"})
    bad = make(ue150, username="ptz", password="wrong", options={"auth": "basic"})

    assert await good._command("#PTS5050") == "pTS5050"
    with pytest.raises(CameraError, match="authentication refused"):
        await bad._command("#PTS5050")
    for driver in (good, bad):
        await driver._http.aclose()


async def test_min_interval_option(ue150):
    driver = make(ue150, options={"min_interval_ms": 120})
    assert driver.min_interval_s == 0.12
    assert make(ue150, options={}).min_interval_s == 0.04  # manual: 40 ms


def test_host_is_required(ue150):
    with pytest.raises(ValueError, match="host"):
        make(ue150, host=None)


async def test_controller_skips_a_camera_without_host():
    ctl = Controller()
    await ctl.set_cameras({"cam1": ControlParams(driver="panasonic_aw")})

    assert ctl.driver("cam1") is None


def test_in_the_catalog():
    entry = next(d for d in drivers.catalog() if d["name"] == "panasonic_aw")

    assert entry["capabilities"]["presets"] == 100
    assert [o["name"] for o in entry["options"]] == ["min_interval_ms", "timeout_ms", "auth"]
    assert list(entry["options"][2]["choices"]) == ["digest", "basic"]


async def test_one_connection_per_command(camera, ue150):
    camera.set_speeds({Axis.PAN: 0.5})
    await camera.flush(1)

    assert ue150.requests[0].headers["connection"] == "close"  # no keep-alive on the camera


async def test_close_without_stop(ue150):
    driver = make(ue150)
    driver.start()
    driver.preset_recall(3)
    await driver.flush(1)
    await driver.close(1, stop=False)  # e.g. osmiracam-ptz after a preset recall

    assert ue150.commands == ["#R02"]
