"""Bridge to the station API (legacy.py), adapter discovery, and the rule
that the agent never imports a module."""

import json
import re
from importlib.metadata import EntryPoint
from pathlib import Path

from conftest import core_config

from osmira_agent import legacy
from osmira_agent.discovery import GROUP, discover
from osmira_agent.store import NodeConfigStore
from osmira_agent.testing import FakeAdapter

AGENT_SRC = Path(__file__).parents[1] / "src" / "osmira_agent"


def test_old_state_is_taken_over_once(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(core_config([("cam1", 1, True)])))
    (tmp_path / "selection.json").write_text('{"outputs": {"1": "cam1"}}')
    (tmp_path / "slots.json").write_text('["cam1", null, null, null]')

    legacy.migrate_state(tmp_path)

    node = NodeConfigStore(tmp_path).load()
    assert node is not None and node["instances"][0]["id"] == "panelTest"
    assert (tmp_path / "panelTest" / "selection.json").exists()
    assert (tmp_path / "panelTest" / "slots.json").exists()
    assert (tmp_path / "config.json.old").exists() and not (tmp_path / "config.json").exists()

    legacy.migrate_state(tmp_path)  # nothing left to do
    assert NodeConfigStore(tmp_path).load() == node


def test_unreadable_old_state_is_left_alone(tmp_path):
    (tmp_path / "config.json").write_text("not json")

    legacy.migrate_state(tmp_path)

    assert NodeConfigStore(tmp_path).load() is None
    assert (tmp_path / "config.json").exists()


def test_discovery_loads_adapters_and_skips_broken_ones():
    points = [
        EntryPoint("fake", "osmira_agent.testing:FakeAdapter", GROUP),
        EntryPoint("broken", "no_such_module:Adapter", GROUP),
    ]

    assert discover(points) == {"fake": FakeAdapter}


def test_the_agent_imports_no_module():
    """Modules depend on the agent, never the reverse (ADR 0019). Only
    legacy.py names a module, until the Core has nodes."""
    pattern = re.compile(r"^\s*(from|import)\s+(osmiracam|osmiraview)\b", re.MULTILINE)
    for path in AGENT_SRC.rglob("*.py"):
        assert not pattern.search(path.read_text()), path
    for path in AGENT_SRC.rglob("*.py"):
        if path.name != "legacy.py":
            assert '"osmiracam"' not in path.read_text(), path
