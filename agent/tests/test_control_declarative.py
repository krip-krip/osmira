"""Declarative drivers (ADR 0018): format checks, and the Panasonic example
sends exactly what the built-in panasonic_aw driver sends."""

import copy
import json
from pathlib import Path

import httpx2
import pytest
from test_control_panasonic import FakeUE150

from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import Axis
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.declarative import DeclarativeDriver
from osmiracam_agent.control.drivers.definition import DefinitionError, Offset, Scale, parse
from osmiracam_agent.control.drivers.panasonic_aw import PanasonicAW

pytestmark = pytest.mark.anyio

EXAMPLE = Path(__file__).parents[3] / "docs" / "drivers" / "examples" / "panasonic_aw_http.json"
PANASONIC = json.loads(EXAMPLE.read_text())
HOST = "192.168.105.51"


def declarative(ue150: FakeUE150, definition: dict | None = None, **params) -> DeclarativeDriver:
    driver = DeclarativeDriver(
        ControlParams(
            driver="panasonic_aw_http", host=HOST, definition=definition or PANASONIC, **params
        ),
        transport=httpx2.MockTransport(ue150),
    )
    driver.min_interval_s = 0.005
    driver.retry_s = 0.01  # type: ignore[misc]
    return driver


def builtin(ue150: FakeUE150, **params) -> PanasonicAW:
    driver = PanasonicAW(
        ControlParams(driver="panasonic_aw", host=HOST, options={"min_interval_ms": 5}, **params),
        transport=httpx2.MockTransport(ue150),
    )
    driver.retry_s = 0.01  # type: ignore[misc]
    return driver


async def play(driver) -> None:
    """Every kind of command, in a fixed order."""
    driver.start()
    for speeds in (
        {Axis.PAN: -1.0, Axis.TILT: 1.0},
        {Axis.PAN: 0.5, Axis.TILT: -0.26},
        {Axis.ZOOM: 1.0},
        {Axis.FOCUS: -0.3},
    ):
        driver.set_speeds(speeds)
        await driver.flush(1)
    for number in (1, 42, 100):
        driver.preset_recall(number)
    driver.preset_store(7)
    driver.autofocus(True)
    driver.autofocus(False)
    await driver.flush(1)
    await driver.stop(1)
    await driver.close(1)


def sent(ue150: FakeUE150) -> list[tuple[str, str, str | None]]:
    return [(r.method, str(r.url), r.headers.get("connection")) for r in ue150.requests]


async def test_panasonic_example_sends_what_the_builtin_driver_sends():
    old, new = FakeUE150(), FakeUE150()

    await play(builtin(old))
    await play(declarative(new))

    assert sent(new) == sent(old)
    assert len(new.requests) > 10


async def test_capabilities_come_from_the_commands():
    driver = declarative(FakeUE150())

    caps = driver.capabilities
    assert (caps.pan_tilt, caps.zoom, caps.focus, caps.autofocus) == (True, True, True, True)
    assert caps.presets == 100
    assert driver.name == "panasonic_aw_http"
    assert driver.min_interval_s == 0.005  # set by the test; the definition says 40 ms
    await driver.close(1, stop=False)


async def test_camera_error_message_from_the_definition():
    ue150 = FakeUE150()
    ue150.standby = True
    driver = declarative(ue150)
    driver.start()

    driver.set_speeds({Axis.PAN: 1.0})
    await driver.flush(1)

    assert driver.last_error == "pan_tilt: camera busy or in standby (eR2:PTS9950)"
    ue150.standby = False
    await driver.close(1)


async def test_missing_command_is_reported_not_sent():
    definition = copy.deepcopy(PANASONIC)
    del definition["commands"]["preset_store"]
    ue150 = FakeUE150()
    driver = declarative(ue150, definition)
    driver.start()

    driver.preset_store(3)
    await driver.flush(1)

    assert ue150.requests == []
    assert driver.last_error == "preset store not supported by this driver"
    await driver.close(1, stop=False)


async def test_stop_command_when_the_definition_has_one():
    definition = copy.deepcopy(PANASONIC)
    definition["commands"]["stop"] = {
        "path": "/cgi-bin/aw_ptz",
        "query": {"cmd": "#PTS5050", "res": "1"},
    }
    ue150 = FakeUE150()
    driver = declarative(ue150, definition)
    driver.start()

    assert await driver.stop(1)

    assert [r.url.params["cmd"] for r in ue150.requests] == ["#PTS5050"]
    await driver.close(1, stop=False)


async def test_registry_uses_the_engine_when_a_definition_is_sent():
    params = ControlParams(driver="anything", host=HOST, definition=PANASONIC)

    driver = drivers.create(params)

    assert isinstance(driver, DeclarativeDriver)
    await driver.close(1, stop=False)


def test_invalid_definition_refuses_the_driver():
    bad = copy.deepcopy(PANASONIC)
    bad["commands"]["zoom"]["query"]["cmd"] = "#Z{speed:sped}"

    with pytest.raises(ValueError, match="unknown value encoding 'sped'"):
        drivers.create(ControlParams(driver="x", host=HOST, definition=bad))


# --- format ---------------------------------------------------------------------------


def test_scale_and_offset_encodings():
    speed = Scale(min=1, center=50, max=99, format="02d")
    assert [speed.encode(v) for v in (-1, -0.5, 0, 0.01, 0.02, 0.5, 1, 5)] == [
        "01", "26", "50", "50", "51", "74", "99", "99",
    ]  # fmt: skip
    visca = Scale(min=-24, center=0, max=24, format="02X")  # asymmetric formats work too
    assert visca.encode(1) == "18" and visca.encode(0) == "00"
    preset = Offset(first=1, count=100, offset=-1, format="02d")
    assert preset.encode(1) == "00" and preset.encode(100) == "99"
    with pytest.raises(ValueError, match="out of range"):
        preset.encode(101)


def test_literal_braces():
    definition = copy.deepcopy(PANASONIC)
    definition["commands"]["zoom"]["query"]["cmd"] = "{{Z}}{speed:speed}"

    zoom = parse(definition).commands["zoom"]

    assert zoom.query[0][1].render({"speed": 1.0}, parse(definition).encodings) == "{Z}99"


def change(path: str, value: object) -> dict:
    definition = copy.deepcopy(PANASONIC)
    *parents, last = path.split(".")
    node = definition
    for key in parents:
        node = node[key]
    if value is None:
        del node[last]
    else:
        node[last] = value
    return definition


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        (change("commands.pan_tilt", None), "commands: 'pan_tilt' is required"),
        (change("commands.tilt_pan", {"path": "/"}), "unknown command 'tilt_pan'"),
        (change("name", "Panasonic AW"), "name: letters a-z"),
        (change("transport.type", "visca"), "transport.type: only 'http'"),
        (change("transport.auth", "ntlm"), "transport.auth"),
        (change("values.speed.format", "s"), "values.speed.format"),
        (change("values.speed.center", 200), "values.speed: needs min <= center <= max"),
        (change("commands.zoom.query.cmd", "#Z{pan:speed}"), "no 'pan' here (variables: speed)"),
        (
            change("commands.preset_recall.query.cmd", "#R{number:speed}"),
            "'number' needs a 'offset' encoding, 'speed' is 'scale'",
        ),
        (change("commands.zoom.query.cmd", "#Z{speed}"), "stray brace"),
        (change("commands.zoom.path", "cgi-bin/aw_ptz"), "commands.zoom.path: must start with /"),
        (change("commands.zoom.method", "PUT"), "commands.zoom.method"),
        (change("response.error.match", "^(eR"), "response.error.match: not a valid expression"),
        (change("response.ok_status", []), "response.ok_status"),
        (change("extra", 1), "definition: unknown field 'extra'"),
    ],
)
def test_definition_errors_say_where(definition, message):
    with pytest.raises(DefinitionError, match=message.replace("(", r"\(").replace(")", r"\)")):
        parse(definition)
