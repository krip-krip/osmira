"""Local settings of OsmiraCam ([osmiracam] of agent.toml) and how the agent
finds the module."""

from pathlib import Path

import pytest
from osmira_agent.discovery import discover
from osmira_agent.settings import load_settings

from osmiracam import settings as cam_settings
from osmiracam.adapter import OsmiraCamAdapter

EXAMPLE = Path(__file__).parents[3] / "agent" / "agent.toml.example"


def test_example_file_gives_the_module_settings(tmp_path):
    copy = tmp_path / "agent.toml"  # the node id it draws goes to tmp_path, not the repo
    copy.write_text(EXAMPLE.read_text())
    agent = load_settings(copy)

    loaded = cam_settings.load(agent.modules["osmiracam"], agent.settings_dir, tmp_path)

    assert loaded.player.http_port == 8081
    assert loaded.player.slots == 4
    assert loaded.player.general["hdmi_mode"] == "1920x1080@50"
    expected = (agent.settings_dir / "../modules/osmiracam/player/osmiracam-player").resolve()
    assert loaded.player.binary == expected
    assert loaded.player.conf_path == tmp_path / "osmiracam-player.conf"  # instance folder
    assert loaded.control.enabled and loaded.tag_srt_streamid


def test_relative_paths_start_at_the_settings_folder(tmp_path):
    data = {"player": {"binary": "bin/osmiracam-player", "conf_path": "here.conf"}}

    loaded = cam_settings.load(data, tmp_path, tmp_path / "state" / "cam-op1")

    assert loaded.player.binary == (tmp_path / "bin" / "osmiracam-player").resolve()
    assert loaded.player.conf_path == (tmp_path / "here.conf").resolve()


@pytest.mark.parametrize("slots", [0, 17])
def test_slots_out_of_range_is_refused(tmp_path, slots):
    with pytest.raises(ValueError, match="slots"):
        cam_settings.load({"player": {"slots": slots}}, tmp_path, tmp_path)


def test_settings_of_other_outputs(tmp_path):
    data = {"player": {"output2": {"connector": "HDMI-A-2"}}}

    loaded = cam_settings.load(data, tmp_path, tmp_path)

    assert loaded.player.outputs == {2: {"connector": "HDMI-A-2"}}


def test_the_agent_finds_the_module():
    """Installed with the agent, OsmiraCam is found by its entry point."""
    assert discover()["osmiracam"] is OsmiraCamAdapter
    assert "panasonic_aw" in [d["name"] for d in OsmiraCamAdapter.catalog()["drivers"]]
