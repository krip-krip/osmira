"""Bridge to the Core API of stations, until the Core has nodes and
instances (ADR 0019, step 4). Everything here goes away then.

- The Core serves one configuration per station: the agent sees it as a node
  running one OsmiraCam instance whose id is the station id.
- agent.toml and the state folder of agents older than ADR 0019 step 3 are
  recognised: old settings are refused with a clear message, the old saved
  configuration is taken over once.

This is the only place of the agent that names a module.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

LEGACY_MODULE = "osmiracam"
OLD_MODULE_KEYS = ("ptzview", "player", "control", "tag_srt_streamid")


def station_to_node(data: dict[str, Any], node_id: str) -> dict[str, Any]:
    """A station configuration seen as the configuration of a node."""
    station_id = data.get("station", {}).get("id", node_id)
    return {
        "node": {"id": node_id},
        "version": data["version"],
        "instances": [
            {
                "id": station_id,
                "module": LEGACY_MODULE,
                "version": data["version"],
                "config": data,
            }
        ],
    }


def check_settings(data: dict[str, Any], path: Path) -> None:
    """Refuse an agent.toml written for the agent before ADR 0019 step 3."""
    old = [key for key in OLD_MODULE_KEYS if key in data]
    if old:
        keys = ", ".join(old)
        raise ValueError(
            f"{path}: {keys} must now be in the table of the module, e.g. "
            f"[{LEGACY_MODULE}.player], [{LEGACY_MODULE}.control] (ADR 0019; "
            "see agent.toml.example)"
        )


def migrate_state(state_dir: Path) -> None:
    """Take over the state saved by an agent older than ADR 0019 step 3:
    config.json becomes node-config.json, selection.json and slots.json go
    to the instance's folder. Done once; the old file is kept as .old."""
    old = state_dir / "config.json"
    new = state_dir / "node-config.json"
    if not old.exists() or new.exists():
        return
    try:
        data = json.loads(old.read_text())
        station_id = data["station"]["id"]
        node = station_to_node(data, station_id)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("old saved configuration %s unreadable, not taken over: %s", old, exc)
        return
    instance_dir = state_dir / station_id
    instance_dir.mkdir(parents=True, exist_ok=True)
    for name in ("selection.json", "slots.json"):
        if (state_dir / name).exists():
            os.replace(state_dir / name, instance_dir / name)
    new.write_text(json.dumps(node, indent=2, ensure_ascii=False))
    os.replace(old, state_dir / "config.json.old")
    log.info("saved configuration of station %s taken over from the older agent", station_id)
