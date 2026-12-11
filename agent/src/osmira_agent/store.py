"""Local copy of the last node configuration, used when the Core is unreachable."""

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def check_node_config(data: Any) -> dict[str, Any]:  # noqa: ANN401
    """The parts of a node configuration the agent relies on; raises ValueError."""
    if not isinstance(data, dict) or not isinstance(data.get("version"), str):
        raise ValueError("no version")
    instances = data.get("instances")
    if not isinstance(instances, list):
        raise ValueError("no instance list")
    for item in instances:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) for key in ("id", "module", "version")
        ):
            raise ValueError(f"bad instance entry: {item!r}"[:200])
        if not isinstance(item.get("config"), dict):
            raise ValueError(f"instance {item['id']} has no config")
    return data


class NodeConfigStore:
    """Keeps the last configuration on disk (JSON, as received)."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "node-config.json"

    def load(self) -> dict[str, Any] | None:
        try:
            return check_node_config(json.loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except ValueError as exc:
            log.warning("ignoring unreadable stored config %s: %s", self.path, exc)
            return None

    def save(self, data: dict[str, Any]) -> None:
        # Write to a temporary file then rename: a power cut never leaves a
        # half-written config behind.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
