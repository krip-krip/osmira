"""osmiracam-ptz with the fake camera."""

import json

import pytest

from osmiracam_agent.control import cli, drivers
from osmiracam_agent.control.drivers.fake import FakeCamera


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
