"""What is left of agents older than ADR 0019 step 3 (the Pi has not run a
newer agent yet): their agent.toml is refused with a clear message, their
saved state is taken over once. Remove after the bench test of ADR 0019
step 6.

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
        node = {
            "node": {"id": station_id},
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
