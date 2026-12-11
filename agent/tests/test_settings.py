import re
import socket
from pathlib import Path

import pytest

from osmira_agent.settings import load_settings

EXAMPLE = Path(__file__).parent.parent / "agent.toml.example"


def test_example_file_loads(tmp_path):
    copy = tmp_path / "agent.toml"  # its state folder goes to tmp_path, not the repo
    copy.write_text(EXAMPLE.read_text())

    settings = load_settings(copy)

    assert re.fullmatch(r"node-[23456789abcdefghjkmnpqrstuvwxyz]{6}", settings.node_id)
    assert (tmp_path / "state" / "node_id").read_text().strip() == settings.node_id
    assert settings.label == socket.gethostname()  # not set: the hostname
    assert settings.status_interval_s == 5
    # Module tables are kept as they are, for the adapters.
    assert settings.modules["osmiracam"]["player"]["http_port"] == 8081
    assert settings.modules["osmiracam"]["control"]["enabled"] is True


def test_the_drawn_id_is_kept_across_starts(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core:8000"\nlabel = " Pi régie "\n')

    first = load_settings(tmp_path / "agent.toml")
    second = load_settings(tmp_path / "agent.toml")

    assert first.node_id == second.node_id
    assert first.label == "Pi régie"


def test_node_id_in_the_file_wins(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core:8000"\nnode_id = "n1"\n')

    settings = load_settings(tmp_path / "agent.toml")

    assert settings.node_id == "n1"
    assert not (tmp_path / "state" / "node_id").exists()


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


def test_log_dir_is_optional_and_relative_to_the_file(tmp_path):
    (tmp_path / "agent.toml").write_text('core_url = "http://core:8000"\n')
    assert load_settings(tmp_path / "agent.toml").log_dir is None

    (tmp_path / "agent.toml").write_text('core_url = "http://core:8000"\nlog_dir = "logs"\n')
    assert load_settings(tmp_path / "agent.toml").log_dir == tmp_path.resolve() / "logs"


def test_the_log_goes_to_the_file_too(tmp_path):
    import logging

    from osmira_agent.__main__ import log_to_file

    handler = log_to_file(tmp_path / "logs")
    try:
        logging.getLogger("osmira_agent.test").warning("written to the file")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
    assert "written to the file" in (tmp_path / "logs" / "agent.log").read_text()


def test_settings_and_stored_config_are_utf8_on_every_platform(tmp_path):
    from osmira_agent.store import NodeConfigStore

    (tmp_path / "agent.toml").write_bytes(
        'core_url = "http://core:8000"\nlabel = "MV régie ✓"\n'.encode()
    )
    assert load_settings(tmp_path / "agent.toml").label == "MV régie ✓"

    store = NodeConfigStore(tmp_path / "state")
    config = {"node": {"id": "node-abcdef"}, "version": "v1", "instances": [], "label": "Régie ✓"}
    store.save(config)
    assert "Régie ✓" in store.path.read_bytes().decode("utf-8")


def test_settings_saved_with_a_bom_or_in_the_windows_encoding_are_read(
    tmp_path, monkeypatch, caplog
):
    from osmira_agent import settings as module

    path = tmp_path / "agent.toml"
    text = 'core_url = "http://core:8000"\nlabel = "Pi régie"\n'
    path.write_bytes(b"\xef\xbb\xbf" + text.encode())  # Notepad "UTF-8 with BOM"
    assert load_settings(path).label == "Pi régie"

    monkeypatch.setattr(module.locale, "getpreferredencoding", lambda _=False: "cp1252")
    path.write_bytes(text.encode("cp1252"))  # Notepad "ANSI"
    assert load_settings(path).label == "Pi régie"
    assert "is not UTF-8" in caplog.text
