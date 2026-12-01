"""/api/instances/{id}/mediamtx: what the Core sees of a MediaMTX server, an
instance of module mediamtx (ADR 0010, ADR 0019). The instance itself is
created and changed with /api/instances."""

from fastapi import APIRouter, Request

from osmiracore.api.deps import CollectorDep, SessionDep
from osmiracore.schemas import ExposedMedia, MediaMtxState
from osmiracore.services import mediamtx, sources, srt

router = APIRouter(prefix="/api/instances", tags=["instances"])


@router.get("/{instance_id}/mediamtx")
def mediamtx_state(instance_id: str, session: SessionDep, collector: CollectorDep) -> MediaMtxState:
    """What the collector last saw: reachable, MediaMTX version, number of paths."""
    mediamtx.get_instance(session, instance_id)
    state = collector.states.get(instance_id)
    return state.public() if state else mediamtx.NOT_POLLED


@router.get("/{instance_id}/mediamtx/paths")
async def exposed_paths(instance_id: str, request: Request, session: SessionDep) -> ExposedMedia:
    """Media exposed by the server, read live from MediaMTX (paths, codec, size,
    readers), and its SRT address read in the MediaMTX configuration."""
    server = mediamtx.get_server(session, instance_id)
    return await srt.exposed_media(
        request.app.state.http, server, sources.sources_of_server(session, instance_id)
    )
