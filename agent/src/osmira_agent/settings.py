"""Local agent settings, read from a TOML file (see agent.toml.example).

The agent only reads its own keys. Each table named after a module
([osmiracam]...) is that module's local settings on this node: the agent
hands it, untouched, to the module's adapter (ADR 0019).
"""

import socket
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from osmira_agent import legacy


@dataclass(frozen=True)
class Settings:
    core_url: str
    # This machine, as declared in the Core.
    node_id: str
    # Where the last configuration received from the Core is kept; each
    # instance has its own folder below it (state/<instance_id>/).
    state_dir: Path
    # Folder of the settings file: relative paths in module settings start there.
    settings_dir: Path = Path(".")
    poll_interval_s: float = 10.0
    request_timeout_s: float = 5.0
    # Pause before reopening the event stream after it broke.
    events_retry_s: float = 2.0
    # Seconds between two status reports to the Core (also the heartbeat).
    status_interval_s: float = 5.0
    # Pause before starting again an instance that failed.
    restart_delay_s: float = 5.0
    # Local settings of each module, by module name (the TOML tables).
    modules: dict[str, dict[str, Any]] = field(default_factory=dict)


def load_settings(path: Path) -> Settings:
    """Read the TOML file. Relative paths are relative to the file's folder."""
    data = tomllib.loads(path.read_text())
    legacy.check_settings(data, path)
    base = path.parent.resolve()

    def resolve(value: str) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (base / p).resolve()

    return Settings(
        core_url=data["core_url"].rstrip("/"),
        # Defaults to the hostname (panelTest...). "station_id": before ADR 0019.
        node_id=data.get("node_id") or data.get("station_id") or socket.gethostname(),
        state_dir=resolve(data.get("state_dir", "state")),
        settings_dir=base,
        poll_interval_s=float(data.get("poll_interval_s", 10.0)),
        request_timeout_s=float(data.get("request_timeout_s", 5.0)),
        events_retry_s=float(data.get("events_retry_s", 2.0)),
        status_interval_s=float(data.get("status_interval_s", 5.0)),
        restart_delay_s=float(data.get("restart_delay_s", 5.0)),
        modules={key: value for key, value in data.items() if isinstance(value, dict)},
    )
