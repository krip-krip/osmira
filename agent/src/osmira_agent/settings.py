"""Local agent settings, read from a TOML file (see agent.toml.example).

The agent only reads its own keys. Each table named after a module
([osmiracam]...) is that module's local settings on this node: the agent
hands it, untouched, to the module's adapter (ADR 0019).
"""

import locale
import logging
import socket
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from osmira_agent import identity, legacy

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    core_url: str
    # This machine: drawn at the first start and kept in state_dir (ADR 0023),
    # unless agent.toml sets node_id.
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
    # Name of the node in the Core (ADR 0023): label in agent.toml, the
    # hostname by default. The Core follows it at each start.
    label: str = ""
    # Folder of the rotated log file agent.log (ADR 0025: a Windows service
    # has no console). None: the log goes to the console only (journald).
    log_dir: Path | None = None


def read_toml_text(path: Path) -> str:
    """TOML is UTF-8 (a BOM is accepted). A file saved in the Windows
    encoding (Notepad of Windows 10 before 1903 saves "ANSI") is still read,
    with a warning."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding = locale.getpreferredencoding(False)
        log.warning("%s is not UTF-8: read as %s; save it as UTF-8", path, encoding)
        return raw.decode(encoding, errors="replace")


def load_settings(path: Path) -> Settings:
    """Read the TOML file. Relative paths are relative to the file's folder."""
    data = tomllib.loads(read_toml_text(path))
    legacy.check_settings(data, path)
    base = path.parent.resolve()

    def resolve(value: str) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (base / p).resolve()

    state_dir = resolve(data.get("state_dir", "state"))
    return Settings(
        core_url=data["core_url"].rstrip("/"),
        # Set by hand only for tests or special cases ("station_id": before
        # ADR 0019); otherwise drawn once and kept in the state folder.
        node_id=data.get("node_id") or data.get("station_id") or identity.node_id(state_dir),
        label=str(data.get("label") or socket.gethostname()).strip(),
        state_dir=state_dir,
        settings_dir=base,
        poll_interval_s=float(data.get("poll_interval_s", 10.0)),
        request_timeout_s=float(data.get("request_timeout_s", 5.0)),
        events_retry_s=float(data.get("events_retry_s", 2.0)),
        status_interval_s=float(data.get("status_interval_s", 5.0)),
        restart_delay_s=float(data.get("restart_delay_s", 5.0)),
        log_dir=resolve(data["log_dir"]) if data.get("log_dir") else None,
        modules={key: value for key, value in data.items() if isinstance(value, dict)},
    )
