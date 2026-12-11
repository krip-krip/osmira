"""/api/sources routes."""

from fastapi import APIRouter, status

from osmiracore.api.deps import BusDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.schemas import SourceCreate, SourceOut, SourceUpdate
from osmiracore.services import sources
from osmiracore.services import status as heartbeat

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("")
def list_sources(
    session: SessionDep, settings: SettingsDep, collector: CollectorDep
) -> list[SourceOut]:
    """`received`: format an online instance currently receives; `server_stream`: the
    stream as a media server sees it; `warnings`: declared values that differ."""
    received = heartbeat.received_media(session, settings.online_timeout_s)
    return [
        sources.to_out(c, received.get(c.id), collector.server_stream(c))
        for c in sources.list_sources(session)
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_source(
    data: SourceCreate, session: SessionDep, bus: BusDep, collector: CollectorDep
) -> SourceOut:
    """`media.pull_url`: a pulled source (ADR 0027), refused when its media
    server is read directly, when its path is in the MediaMTX configuration
    (last report of the agent) or already pulled from another URL (409)."""
    source = sources.create_source(session, data, collector.configured_paths)
    bus.sync(session)
    return sources.to_out(source)


@router.get("/{source_id}")
def get_source(
    source_id: str, session: SessionDep, settings: SettingsDep, collector: CollectorDep
) -> SourceOut:
    received = heartbeat.received_media(session, settings.online_timeout_s)
    source = sources.get_source(session, source_id)
    return sources.to_out(source, received.get(source_id), collector.server_stream(source))


@router.put("/{source_id}")
def update_source(
    source_id: str, data: SourceUpdate, session: SessionDep, bus: BusDep, collector: CollectorDep
) -> SourceOut:
    """Full replacement: a pulled source without `media.pull_url` stops being
    pulled, and the agent removes its path from MediaMTX."""
    source = sources.update_source(session, source_id, data, collector.configured_paths)
    bus.sync(session)
    return sources.to_out(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: str, session: SessionDep, bus: BusDep) -> None:
    """Delete a source; instance rights and selections on it go with it."""
    sources.delete_source(session, source_id)
    bus.sync(session)
