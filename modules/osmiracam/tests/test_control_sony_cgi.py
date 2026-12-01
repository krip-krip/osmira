"""Sony FR7 CGI driver against a fake FR7 answering like the real one."""

import asyncio
import base64

import httpx2
import pytest

from osmiracam.control import drivers
from osmiracam.control.actions import Axis
from osmiracam.control.controller import Controller
from osmiracam.control.drivers.base import CameraError, ControlParams
from osmiracam.control.drivers.sony_cgi import SonyCGI, magnitude, pan_tilt_param

pytestmark = pytest.mark.anyio

HOST = "192.168.105.111"
# Values each settable parameter accepts (from the camera's capability.json).
DIRECTIONS = {"left", "right", "up", "down", "up-left", "up-right", "down-left", "down-right"}


def _valid(param: str, value: str, speed_step: str, focus_mode: str) -> bool:
    parts = value.split(",")
    if param == "PanTiltMove":
        top = 24 if speed_step == "normal" else 50
        if parts == ["stop", "0", "0"]:
            return True
        return (
            len(parts) == 3
            and parts[0] in DIRECTIONS
            and all(p.isdigit() and int(p) <= top for p in parts[1:])
        )
    if param == "ZoomMove":
        return parts == ["stop", "0"] or (
            len(parts) == 2 and parts[0] in ("tele", "wide") and 0 <= int(parts[1]) <= 32766
        )
    if param == "FocusMode":
        return value in ("auto", "manual")
    if param == "AbsoluteFocus":  # display only in autofocus
        return focus_mode == "manual" and len(value) == 4 and int(value, 16) >= 0
    if param == "PresetCall":
        return len(parts) == 2 and 1 <= int(parts[0]) <= 256 and 1 <= int(parts[1]) <= 25
    if param == "PresetSet":
        return len(parts) == 3 and 1 <= int(parts[0]) <= 100 and parts[2] == "on"
    return False


class FakeFR7:
    """Handler for httpx2.MockTransport: records commands, answers like the camera."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.requests: list[httpx2.Request] = []
        self.inquiries = 0
        self.speed_step = "extended"
        self.credentials: tuple[str, str] | None = None  # require Basic auth
        self.hang = False
        self.focus_mode = "manual"
        self.focus = 0x9A63

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.hang:
            raise httpx2.ReadTimeout("no answer", request=request)
        if not request.headers.get("referer", "").startswith(f"http://{HOST}"):
            return httpx2.Response(403)
        if self.credentials is not None:
            expected = "Basic " + base64.b64encode(":".join(self.credentials).encode()).decode()
            if request.headers.get("authorization") != expected:
                return httpx2.Response(401)
        path, params = request.url.path, dict(request.url.params)
        if path == "/command/inquiry.cgi" and params == {"inq": "ptzf"}:
            self.inquiries += 1
            body = (
                f"AbsoluteFocus={self.focus:04x}&AbsolutePTZF=008ee,0043c,0b88,{self.focus:04x}"
                f"&FocusMode={self.focus_mode}&PanTiltSpeedStep={self.speed_step}"
            )
            return httpx2.Response(200, text=body)
        cgi = {"/command/ptzf.cgi", "/command/presetposition.cgi"}
        if path not in cgi or len(params) != 1:
            return httpx2.Response(404)
        ((param, value),) = params.items()
        if not _valid(param, value, self.speed_step, self.focus_mode):
            return httpx2.Response(400)
        if param == "AbsoluteFocus":
            self.focus = int(value, 16)
        self.commands.append(f"{param}={value}")
        return httpx2.Response(204)


@pytest.fixture
def fr7():
    return FakeFR7()


def make(fr7: FakeFR7, **params: object) -> SonyCGI:
    params.setdefault("host", HOST)
    params.setdefault("options", {"min_interval_ms": 5})
    driver = SonyCGI(
        ControlParams(driver="sony_cgi", **params),  # type: ignore[arg-type]
        transport=httpx2.MockTransport(fr7),
    )
    driver.retry_s = 0.01  # type: ignore[misc]
    return driver


@pytest.fixture
async def camera(fr7):
    driver = make(fr7)
    driver.start()
    yield driver
    fr7.hang = False
    await driver.close(timeout=1)


@pytest.mark.parametrize(
    ("value", "maximum", "size"),
    [(0, 50, 0), (0.001, 50, 1), (-0.5, 50, 25), (1, 50, 50), (-3, 24, 24), (0.5, 32766, 16383)],
)
def test_magnitude(value, maximum, size):
    assert magnitude(value, maximum) == size


@pytest.mark.parametrize(
    ("pan", "tilt", "param"),
    [
        (0, 0, "stop,0,0"),
        (1, 0, "right,50,0"),
        (-1, 0, "left,50,0"),
        (0, 0.5, "up,0,25"),
        (0, -0.5, "down,0,25"),
        (-0.2, 0.4, "up-left,10,20"),
        (0.2, -1, "down-right,10,50"),
    ],
)
def test_pan_tilt_param(pan, tilt, param):
    assert pan_tilt_param(pan, tilt, 50) == param


async def test_pan_tilt_zoom(camera, fr7):
    camera.set_speeds({Axis.PAN: -1.0, Axis.TILT: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.ZOOM: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.ZOOM: -0.5})
    await camera.flush(1)

    assert fr7.commands == [
        "PanTiltMove=up-left,50,50",
        "ZoomMove=tele,32766",
        "ZoomMove=wide,16383",
    ]
    assert camera.error_count == 0


async def test_request_url_and_headers(camera, fr7):
    camera.set_speeds({Axis.PAN: 0.5})
    await camera.flush(1)

    request = fr7.requests[-1]
    assert str(request.url) == f"http://{HOST}/command/ptzf.cgi?PanTiltMove=right%2C25%2C0"
    assert request.headers["referer"] == f"http://{HOST}/"


async def test_speed_step_read_at_start(fr7):
    driver = make(fr7)
    driver.start()
    await driver.flush(1)
    assert fr7.inquiries == 1
    assert fr7.commands == []
    await driver.close(1)


async def test_speed_step_read_once(camera, fr7):
    camera.set_speeds({Axis.PAN: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.PAN: 0.5})
    await camera.flush(1)

    assert fr7.inquiries == 1
    assert fr7.commands == ["PanTiltMove=right,50,0", "PanTiltMove=right,25,0"]


async def test_normal_speed_step(fr7):
    fr7.speed_step = "normal"
    driver = make(fr7)
    driver.start()
    driver.set_speeds({Axis.TILT: -1.0})
    await driver.flush(1)
    await driver.close(1)

    assert fr7.commands[0] == "PanTiltMove=down,0,24"


async def test_speed_step_read_again_after_a_refusal(camera, fr7):
    camera.set_speeds({Axis.PAN: 1.0})
    await camera.flush(1)
    fr7.speed_step = "normal"  # changed on the camera: 50 is now refused
    camera.set_speeds({Axis.PAN: -1.0})
    await asyncio.sleep(0.1)

    assert fr7.inquiries == 2
    assert fr7.commands[-1] == "PanTiltMove=left,24,0"
    assert camera.last_error is None


async def test_fixed_max_speed_option(fr7):
    driver = make(fr7, options={"min_interval_ms": 5, "pan_tilt_max_speed": "24"})
    driver.start()
    driver.set_speeds({Axis.PAN: 1.0})
    await driver.flush(1)
    await driver.close(1)

    assert fr7.inquiries == 0
    assert fr7.commands[0] == "PanTiltMove=right,24,0"


async def test_stop_goes_before_the_inquiry(fr7):
    driver = make(fr7)
    driver.start()
    driver.request_stop()
    await driver.flush(1)
    await driver.close(1, stop=False)

    paths = [r.url.path for r in fr7.requests]
    assert paths == ["/command/ptzf.cgi", "/command/ptzf.cgi", "/command/inquiry.cgi"]
    assert fr7.commands == ["PanTiltMove=stop,0,0", "ZoomMove=stop,0"]


async def test_presets_and_autofocus(camera, fr7):
    camera.preset_recall(1)
    camera.preset_store(100)
    camera.autofocus(False)
    camera.autofocus(True)
    await camera.flush(1)

    assert fr7.commands == [
        "PresetCall=1,25",
        "PresetSet=100,,on",
        "FocusMode=manual",
        "FocusMode=auto",
    ]


async def test_preset_speed_option(fr7):
    driver = make(fr7, options={"min_interval_ms": 5, "preset_speed": 99})
    driver.start()
    driver.preset_recall(3)
    await driver.flush(1)
    await driver.close(1)

    assert fr7.commands[0] == "PresetCall=3,25"  # clamped to the camera's maximum


@pytest.mark.parametrize("number", [0, 101])
async def test_preset_out_of_range(camera, fr7, number):
    camera.preset_recall(number)
    await camera.flush(1)

    assert fr7.commands == []
    assert camera.last_error == f"preset {number} out of range (1 to 100)"


async def test_refused_command(fr7):
    driver = make(fr7)
    with pytest.raises(CameraError, match=r"refused by the camera \(HTTP 400\)"):
        await driver._command("ptzf.cgi", "PanTiltMove", "sideways,1,1")
    await driver._http.aclose()


async def test_timeout_then_stop_retried(camera, fr7):
    fr7.hang = True
    camera.request_stop()
    await asyncio.sleep(0.1)
    assert camera.last_error == "PanTiltMove=stop,0,0: no answer (timeout)"

    fr7.hang = False
    assert await camera.stop(1)
    assert camera.last_error is None


async def test_authentication(fr7):
    fr7.credentials = ("admin", "secret")
    good = make(fr7, username="admin", password="secret", options={"auth": "basic"})
    bad = make(fr7, username="admin", password="wrong", options={"auth": "basic"})

    await good._command("ptzf.cgi", "PanTiltMove", "stop,0,0")
    with pytest.raises(CameraError, match="authentication refused"):
        await bad._command("ptzf.cgi", "PanTiltMove", "stop,0,0")
    for driver in (good, bad):
        await driver._http.aclose()


async def test_port_in_url_and_referer(fr7):
    driver = make(fr7, port=8080)
    driver.start()
    driver.set_speeds({Axis.ZOOM: 0.5})
    await driver.flush(1)
    await driver.close(1)

    assert fr7.requests[0].url.port == 8080
    assert fr7.requests[0].headers["referer"] == f"http://{HOST}:8080/"


def test_host_is_required(fr7):
    with pytest.raises(ValueError, match="host"):
        make(fr7, host=None)


async def test_controller_skips_a_camera_without_host():
    ctl = Controller()
    await ctl.set_cameras({"cam1": ControlParams(driver="sony_cgi")})

    assert ctl.driver("cam1") is None


def test_in_the_catalog():
    entry = next(d for d in drivers.catalog() if d["name"] == "sony_cgi")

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
        "preset_speed",
        "focus_max_step",
    ]


def focus_steps(fr7: FakeFR7) -> list[int]:
    return [int(c.split("=")[1], 16) for c in fr7.commands if c.startswith("AbsoluteFocus=")]


async def test_focus_steps_from_the_current_position(camera, fr7):
    await camera.flush(1)  # speed step read at start
    camera.set_speeds({Axis.FOCUS: -0.4})  # L2: near = higher value
    await asyncio.sleep(0.35)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)

    steps = focus_steps(fr7)
    assert len(steps) >= 3  # held: repeated every 0.1 s
    assert steps == [0x9A63 + 2048 * (i + 1) for i in range(len(steps))]  # 0.4 x 5120
    assert fr7.inquiries == 2  # speed step, then the position at the press


async def test_focus_far_reads_the_position_again_at_each_press(camera, fr7):
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)
    fr7.focus = 0x8000  # moved meanwhile (autofocus, web app)
    camera.set_speeds({Axis.FOCUS: 1.0})
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)

    assert focus_steps(fr7)[0] == 0x9A63 - 5120
    assert 0x8000 - 5120 in focus_steps(fr7)
    assert fr7.inquiries == 3


async def test_focus_stays_in_range(camera, fr7):
    await camera.flush(1)
    fr7.focus = 0xF000
    camera.set_speeds({Axis.FOCUS: -1.0})
    await asyncio.sleep(0.35)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)

    assert focus_steps(fr7) == [0xFFFF]  # then nothing more to send
    assert camera.error_count == 0


async def test_focus_ignored_in_autofocus(camera, fr7, caplog):
    await camera.flush(1)
    fr7.focus_mode = "auto"
    camera.set_speeds({Axis.FOCUS: 1.0})
    await asyncio.sleep(0.35)
    camera.set_speeds({Axis.FOCUS: 0.0})
    await camera.flush(1)

    assert focus_steps(fr7) == []
    assert fr7.inquiries == 2  # read once for this press, not at every repeat
    assert camera.last_error is None
    assert "camera is in autofocus" in caplog.text


async def test_focus_max_step_option(fr7):
    driver = make(fr7, options={"min_interval_ms": 5, "focus_max_step": 100})
    driver.start()
    driver.set_speeds({Axis.FOCUS: 0.5})
    await driver.flush(1)
    await driver.close(1)

    assert focus_steps(fr7)[0] == 0x9A63 - 50


async def test_stop_does_not_touch_the_focus(camera, fr7):
    await camera.flush(1)
    camera.set_speeds({Axis.FOCUS: 1.0})
    await camera.flush(1)
    assert await camera.stop(1)
    count = len(focus_steps(fr7))
    await asyncio.sleep(0.25)

    assert fr7.commands[-2:] == ["PanTiltMove=stop,0,0", "ZoomMove=stop,0"]
    assert len(focus_steps(fr7)) == count  # no more steps after the stop
