"""/api/instances/{id}/mediamtx: what the Core sees of a MediaMTX server, an
instance of module mediamtx (ADR 0010, ADR 0019), read by the Core itself
("direct") or by the agent of its node. The instance itself is created and
changed with /api/instances."""

from fastapi import APIRouter, Request

from osmiracore.api.deps import CollectorDep, SessionDep, SettingsDep
from osmiracore.schemas import ExposedMedia, MediaMtxState
from osmiracore.services import mediamtx, sources, srt

router = APIRouter(prefix="/api/instances", tags=["instances"])


@router.get("/{instance_id}/mediamtx")
def mediamtx_state(
    instance_id: str, session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> MediaMtxState:
    """How it is read (read_by, node_id) and what was last seen: reachable,
    MediaMTX version, number of paths, or why it cannot be read."""
    server = mediamtx.get_server(session, instance_id)
    return mediamtx.state_of(
        session, server, collector.states.get(instance_id), settings.online_timeout_s
    )


@router.get("/{instance_id}/mediamtx/paths")
async def exposed_paths(
    instance_id: str, request: Request, session: SessionDep, collector: CollectorDep
) -> ExposedMedia:
    """Media exposed by the server (paths, codec, size, readers) and its SRT
    address read in the MediaMTX configuration: read live when the Core reads
    it, from the agent's last report otherwise (seconds_since). Each path has
    its origin (osmira: kept by Osmira for a pulled source; mediamtx: its own
    configuration), and `pulled` lists the pulled paths with their state
    (ADR 0027)."""
    server = mediamtx.get_server(session, instance_id)
    return await srt.exposed_media(
        request.app.state.http,
        server,
        sources.sources_of_server(session, instance_id),
        collector.states.get(instance_id),
        pulled=sources.pulled_paths(session, instance_id),
    )
