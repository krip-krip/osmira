"""osmiracam-ptz with the fake camera."""

import asyncio
import contextlib
import json

import pytest

from osmiracam_agent.control import cli, drivers, profiles
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.fake import FakeCamera
from osmiracam_agent.control.inputs.base import (
    Axis,
    Button,
    DeviceAdded,
    DeviceInfo,
    DeviceLost,
    Indicator,
    Pulse,
)
from osmiracam_agent.control.inputs.fake import FakeInput


@pytest.fixture
def created(monkeypatch):
    """Keep the drivers the tool creates, to look at what they received."""
    made: list[FakeCamera] = []
    real_create = drivers.create

    def create(params):
        driver = real_create(params)
        made.append(driver)
        return driver

    monkeypatch.setattr(drivers, "create", create)
    return made


def test_move_then_stop(created):
    assert cli.main(["--driver", "fake", "move", "0.3", "-0.2", "--duration", "0.05"]) == 0

    assert created[0].commands("pan_tilt") == [(0.3, -0.2), (0.0, 0.0)]


def test_preset_is_not_followed_by_a_stop(created):
    assert cli.main(["--driver", "fake", "preset", "recall", "2"]) == 0

    assert [(s.command, s.args) for s in created[0].sent] == [("preset_recall", (2,))]


def test_refused_commands_give_exit_code_1(created, capsys):
    code = cli.main(["--driver", "fake", "--option", "fail=1000", "zoom", "1", "--duration", "0"])

    assert code == 1
    assert "stop NOT confirmed" in capsys.readouterr().err


def test_missing_host_is_reported(capsys):
    assert cli.main(["move", "0", "0"]) == 2
    assert "host" in capsys.readouterr().err


def test_catalog(capsys):
    assert cli.main(["catalog"]) == 0

    catalog = json.loads(capsys.readouterr().out)
    names = [d["name"] for d in catalog["drivers"]]
    assert "fake" in names and "panasonic_aw" in names
    assert [i["name"] for i in catalog["inputs"]] == ["evdev", "fake"]
    assert catalog["gamepads"][0]["id"] == "ds4"


def test_inputs_without_permission(tmp_path, capsys):
    (tmp_path / "event0").touch()  # a device file this user cannot use as a device
    assert cli.list_inputs(str(tmp_path)) == 1
    assert "input' group" in capsys.readouterr().out


# --- drive (fake gamepad, fake camera) -------------------------------------------------

PAD = "evdev:054c:05c4:90:fb:a6:b8:c3:00"
DS4 = DeviceInfo("Wireless Controller", 0x054C, 0x05C4, "gamepad")


async def run_drive(
    *events, later=(), allow_store=False, profile=None, wait=0.15, feedback=True, rumble=False
):
    """drive() with a fake input sending `events` (then `later` after 50 ms),
    stopped like Ctrl+C."""
    pad = FakeInput()
    pad.send(DeviceAdded(PAD, DS4), *events)
    asyncio.get_running_loop().call_later(0.05, pad.send, *later)
    params = ControlParams(driver="fake", options={})
    task = asyncio.create_task(
        cli.drive(params, profile, allow_store, input_module=pad, feedback=feedback, rumble=rumble)
    )
    await asyncio.sleep(wait)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    return pad


@pytest.mark.anyio
async def test_drive_moves_then_stops_at_the_end(created, capsys):
    await run_drive(Axis(PAD, "ABS_X", 1.0))

    camera = created[0]
    assert camera.commands("pan_tilt")[0] == (0.0, 0.0)  # stop at start
    assert (1.0, 0.0) in camera.commands("pan_tilt")
    assert camera.commands("pan_tilt")[-1] == (0.0, 0.0)  # stop on the way out
    assert "pan   +1.00" in capsys.readouterr().out


@pytest.mark.anyio
async def test_drive_stops_when_the_gamepad_is_lost(created):
    await run_drive(Axis(PAD, "ABS_X", 1.0), later=[DeviceLost(PAD)], wait=0.4)

    pan_tilt = [s for s in created[0].sent if s.command == "pan_tilt"]
    moved = next(i for i, s in enumerate(pan_tilt) if s.args == (1.0, 0.0))
    stop = pan_tilt[moved + 1]
    assert stop.args == (0.0, 0.0)
    assert stop.at - pan_tilt[0].at < 0.2  # sent at the loss (50 ms), not at Ctrl+C (400 ms)


@pytest.mark.anyio
async def test_drive_never_stores_a_preset_without_allow_store(created, capsys):
    long_press = [Button(PAD, "BTN_SOUTH", True)]
    await run_drive(*long_press, wait=1.7)  # longer than the 1.5 s long press

    assert created[0].commands("preset_store") == []
    assert "storing is disabled" in capsys.readouterr().out


@pytest.mark.anyio
async def test_drive_reports_a_bad_profile(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"id": "bad", "axes": {"ABS_X": {"action": "roll"}}}))

    params = ControlParams(driver="fake", options={})
    assert await cli.drive(params, bad, False, input_module=FakeInput()) == 2
    assert "unknown axis 'roll'" in capsys.readouterr().err


def test_profile_prints_an_editable_builtin_profile(capsys, tmp_path):
    assert cli.main(["profile"]) == 0
    printed = tmp_path / "p.json"
    printed.write_text(capsys.readouterr().out)

    [loaded] = cli.load_profiles(printed)
    assert loaded.id == "ds4-default"


@pytest.mark.anyio
async def test_drive_feedback(created):
    pad = await run_drive(Button(PAD, "BTN_EAST", True), Button(PAD, "BTN_EAST", False))

    assert pad.indicators[0] == (PAD, Indicator.READY)
    assert pad.pulses == []  # no rumble: the built-in profile does not ask for it
    assert created[0].commands("preset_recall") == [(2,)]


@pytest.mark.anyio
async def test_drive_rumble_on_request(created):
    pad = await run_drive(
        Button(PAD, "BTN_EAST", True), Button(PAD, "BTN_EAST", False), rumble=True
    )

    assert pad.pulses == [(PAD, Pulse.CONFIRM)]  # preset 2 recalled


@pytest.mark.anyio
async def test_drive_rumble_from_the_profile(created, tmp_path):
    profile = tmp_path / "p.json"
    profile.write_text(json.dumps({**profiles.DS4_DEFAULT, "rumble": {"preset_recall": True}}))
    pad = await run_drive(
        Button(PAD, "BTN_EAST", True), Button(PAD, "BTN_EAST", False), profile=profile
    )

    assert pad.pulses == [(PAD, Pulse.CONFIRM)]


@pytest.mark.anyio
async def test_drive_without_feedback(created):
    pad = await run_drive(
        Button(PAD, "BTN_EAST", True), Button(PAD, "BTN_EAST", False), feedback=False
    )

    assert pad.indicators == [] and pad.pulses == []


def test_definition_file_is_tried_with_the_declarative_engine(created, tmp_path):
    from test_control_declarative import PANASONIC

    from osmiracam_agent.control.drivers.declarative import DeclarativeDriver

    path = tmp_path / "driver.json"
    path.write_text(json.dumps(PANASONIC))

    # No camera at that address: the driver is built, the stop is not confirmed.
    code = cli.main(["--definition", str(path), "--host", "127.0.0.1", "--port", "9", "stop"])

    assert isinstance(created[0], DeclarativeDriver) and code == 1


def test_invalid_definition_file_is_explained(tmp_path, capsys):
    path = tmp_path / "driver.json"
    path.write_text('{"name": "x", "commands": {}}')

    assert cli.main(["--definition", str(path), "--host", "127.0.0.1", "stop"]) == 2
    assert "'pan_tilt' is required" in capsys.readouterr().err


def test_catalog_announces_the_declarative_engine(capsys):
    assert cli.main(["catalog"]) == 0

    assert json.loads(capsys.readouterr().out)["engines"] == {"http": 1}
