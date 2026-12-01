"""Instances of module mediamtx: MediaMTX servers (ADR 0010, ADR 0019).

Their settings (schemas.MediaMtxSettings) live in the instance. The Core reads
the API of those it reaches itself (no node) for SRT statistics and exposed
paths; instances read the sources' streams at their SRT address.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Instance
from osmiracore.schemas import MediaMtxState
from osmiracore.services.errors import NotFoundError

MODULE = "mediamtx"
DEFAULT_SRT_PORT = 8890

NOT_POLLED = MediaMtxState(reachable=None, last_ok=None, last_error=None, version=None, paths=0)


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
    node_id: str | None = None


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


def stored_settings(new: dict[str, Any], old: dict[str, Any] | None) -> dict[str, Any]:
    """Settings to store, from validated MediaMtxSettings: the API URL without
    its trailing slash, the default SRT address (API host, port 8890), and the
    stored password kept when none is sent ("" clears it)."""
    api_url = str(new["api_url"]).rstrip("/")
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


def list_servers(session: Session) -> list[MediaMtxServer]:
    query = select(Instance).where(Instance.module == MODULE).order_by(Instance.id)
    return [server_of(i) for i in session.scalars(query)]


def read_by_core(session: Session) -> list[MediaMtxServer]:
    """Enabled servers the Core reads itself (no node)."""
    query = (
        select(Instance)
        .where(Instance.module == MODULE, Instance.enabled, Instance.node_id.is_(None))
        .order_by(Instance.id)
    )
    return [server_of(i) for i in session.scalars(query)]


def get_instance(session: Session, instance_id: str) -> Instance:
    instance = session.get(Instance, instance_id)
    if instance is None or instance.module != MODULE:
        raise NotFoundError(f"media server '{instance_id}' not found")
    return instance


def get_server(session: Session, instance_id: str) -> MediaMtxServer:
    return server_of(get_instance(session, instance_id))
