import socket
from pathlib import Path

import pytest

from osmira_agent.settings import load_settings

EXAMPLE = Path(__file__).parent.parent / "agent.toml.example"


def test_example_file_loads():
    settings = load_settings(EXAMPLE)

    assert settings.node_id == socket.gethostname()  # not set: the hostname
    assert settings.status_interval_s == 5
    # Module tables are kept as they are, for the adapters.
    assert settings.modules["osmiracam"]["player"]["http_port"] == 8081
    assert settings.modules["osmiracam"]["control"]["enabled"] is True


def test_relative_paths_are_relative_to_the_file(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core:8000/"\nnode_id = "n1"\n')

    settings = load_settings(tmp_path / "agent.toml")

    assert settings.core_url == "http://core:8000"
    assert settings.state_dir == (tmp_path / "state").resolve()
    assert settings.settings_dir == tmp_path.resolve()


def test_explicit_node_id_wins(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core"\nnode_id = "site1-srv"\n')

    assert load_settings(tmp_path / "agent.toml").node_id == "site1-srv"


def test_station_id_of_older_files_is_the_node_id(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core"\nstation_id = "panelTest"\n')

    assert load_settings(tmp_path / "agent.toml").node_id == "panelTest"


@pytest.mark.parametrize(
    "text",
    [
        "[ptzview]\nslots = 4\n",
        "[player]\nslots = 4\n",
        "[control]\nenabled = true\n",
        "tag_srt_streamid = true\n",
    ],
)
def test_module_settings_at_the_top_are_refused(tmp_path, text):
    """agent.toml of the agent before ADR 0019 step 3: a clear message."""
    (tmp_path / "agent.toml").write_text('core_url = "http://core"\n' + text)

    with pytest.raises(ValueError, match=r"\[osmiracam\.player\]"):
        load_settings(tmp_path / "agent.toml")
