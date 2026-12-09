"""Instances of module mediamtx: MediaMTX servers (ADR 0010, ADR 0019).

Their settings (schemas.MediaMtxSettings) live in the instance. Two ways to
read the MediaMTX API, for SRT statistics and exposed paths:
- **direct** (no node): the Core calls the API itself (services.srt);
- **through an agent** (node_id set): the agent of that node reads the local
  API and sends the answers in its status; the Core parses them the same way.
Instances read the sources' streams at the SRT address in both cases.
"""

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, NodeStatus
from osmiracore.schemas import MediaMtxState
from osmiracore.services.errors import NotFoundError

if TYPE_CHECKING:
    from osmiracore.services.srt import ServerState

MODULE = "mediamtx"
DEFAULT_SRT_PORT = 8890
# API address an agent reads when none is given (MediaMTX on the same machine).
LOCAL_API_URL = "http://127.0.0.1:9997"


@dataclass(frozen=True)
class MediaMtxServer:
    """What the Core needs to read a MediaMTX server, from its instance."""

    id: str
    label: str
    api_url: str
    srt_address: str
    api_username: str | None = None
    api_password: str | None = None
    enabled: bool = True
    # None: read by the Core ("direct"); else read by the agent of this node.
    node_id: str | None = None

    @property
    def read_by(self) -> str:
        return "core" if self.node_id is None else "agent"


def server_of(instance: Instance) -> MediaMtxServer:
    settings = instance.settings or {}
    return MediaMtxServer(
        id=instance.id,
        label=instance.label,
        api_url=settings.get("api_url", ""),
        srt_address=settings.get("srt_address", ""),
        api_username=settings.get("api_username"),
        api_password=settings.get("api_password"),
        enabled=instance.enabled,
        node_id=instance.node_id,
    )


def stored_settings(
    new: dict[str, Any], old: dict[str, Any] | None, node_id: str | None
) -> dict[str, Any]:
    """Settings to store, from validated MediaMtxSettings: the API URL without
    its trailing slash (through an agent, default: MediaMTX on that machine),
    the default SRT address when the Core reads it (API host, port 8890; the
    schema requires one through an agent), and the stored password kept when
    none is sent ("" clears it)."""
    default_url = LOCAL_API_URL if node_id is not None else ""
    api_url = str(new.get("api_url") or default_url).rstrip("/")
    password = new.get("api_password")
    if password is None:
        password = (old or {}).get("api_password")
    return {
        "api_url": api_url,
        "srt_address": new.get("srt_address") or f"{urlsplit(api_url).hostname}:{DEFAULT_SRT_PORT}",
        "api_username": new.get("api_username") or None,
        "api_password": password or None,
    }


def public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Settings without the password, which is never returned."""
    public = {k: v for k, v in settings.items() if k != "api_password"}
    public["password_set"] = bool(settings.get("api_password"))
    return public


def not_read(server: MediaMtxServer, error: str | None = None) -> MediaMtxState:
    return MediaMtxState(
        read_by=server.read_by,  # type: ignore[arg-type]
        node_id=server.node_id,
        reachable=None,
        last_ok=None,
        last_error=error,
        version=None,
        paths=0,
    )


def state_of(
    session: Session,
    server: MediaMtxServer,
    seen: "ServerState | None",
    online_timeout_s: float,
    now: float | None = None,
) -> MediaMtxState:
    """What the user needs to know about a server. Direct: what the Core read.
    Through an agent: first whether the node reports and runs the module,
    then what the agent read."""
    now = time.time() if now is None else now
    if not server.enabled:
        return not_read(server)
    if seen is not None and seen.read_by != server.read_by:
        seen = None  # read the other way until just now: not this mode's data
    state = seen.public(server, now) if seen is not None else not_read(server)
    if server.node_id is None:
        return state
    node = server.node_id
    row = session.get(NodeStatus, node)
    if row is None:
        return not_read(server, f"node {node} has never sent a status (is its agent running?)")
    age = now - row.received_at
    problem = None
    waiting = None  # normal for a few seconds after a change: not a failure
    if age > online_timeout_s:
        problem = f"node {node} offline (last status {age:.0f} s ago)"
    else:
        reports = row.payload.get("instances") or []
        report = next((i for i in reports if i.get("id") == server.id), None)
        if report is None:
            waiting = f"waiting for the agent of node {node} to apply its configuration"
        elif report.get("state") == "missing":
            problem = f"the mediamtx module is not installed on node {node}"
        elif report.get("state") == "failed":
            problem = f"failed on node {node}: {report.get('error')}"
        elif report.get("state") == "idle":
            waiting = f"waiting for the agent of node {node} to start it"
        elif report.get("state") != "running":
            problem = f"{report.get('state')} on node {node}"
    if problem is not None:
        return state.model_copy(update={"reachable": False, "last_error": problem})
    if waiting is not None:
        return not_read(server, waiting)
    if seen is None:
        return not_read(server, f"waiting for the first report of the agent of node {node}")
    return state


def list_servers(session: Session) -> list[MediaMtxServer]:
    query = select(Instance).where(Instance.module == MODULE).order_by(func.lower(Instance.label))
    return [server_of(i) for i in session.scalars(query)]


def read_by_core(session: Session) -> list[MediaMtxServer]:
    """Enabled servers the Core reads itself (no node)."""
    query = (
        select(Instance)
        .where(Instance.module == MODULE, Instance.enabled, Instance.node_id.is_(None))
        .order_by(func.lower(Instance.label))
    )
    return [server_of(i) for i in session.scalars(query)]


def get_instance(session: Session, instance_id: str) -> Instance:
    instance = session.get(Instance, instance_id)
    if instance is None or instance.module != MODULE:
        raise NotFoundError(f"media server '{instance_id}' not found")
    return instance


def get_server(session: Session, instance_id: str) -> MediaMtxServer:
    return server_of(get_instance(session, instance_id))
