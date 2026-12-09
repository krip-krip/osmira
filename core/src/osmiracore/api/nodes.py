"""/api/nodes routes (ADR 0019): the machines, and what their agent uses:
configuration, event stream, status (heartbeat), catalog, metrics."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.orm import Session, sessionmaker

from osmiracore.api.deps import BusDep, CodecsDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.schemas import (
    InstanceOut,
    NodeAnnounce,
    NodeCatalogOut,
    NodeConfig,
    NodeCreate,
    NodeMetricsSeries,
    NodeOut,
    NodeStatusIn,
    NodeStatusOut,
    NodeUpdate,
)
from osmiracore.services import catalog, config, events, instances, node_metrics, nodes
from osmiracore.services import status as heartbeat

router = APIRouter(prefix="/api/nodes", tags=["nodes"])


@router.get("")
def list_nodes(session: SessionDep) -> list[NodeOut]:
    return [nodes.to_out(n) for n in nodes.list_nodes(session)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_node(data: NodeCreate, session: SessionDep, bus: BusDep) -> NodeOut:
    node = nodes.create_node(session, data)
    bus.sync(session)
    return nodes.to_out(node)


@router.post("/{node_id}/announce")
def announce_node(
    node_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,32}$")],
    data: NodeAnnounce,
    session: SessionDep,
    bus: BusDep,
    response: Response,
) -> NodeOut:
    """An agent tells who it is at start (ADR 0023): an unknown node is added at
    once (201), a known one takes the label of its settings (200); a label used
    by another node is refused (409)."""
    node, created = nodes.announce(session, node_id, data)
    if created:
        response.status_code = status.HTTP_201_CREATED
    bus.sync(session)
    return nodes.to_out(node)


@router.get("/{node_id}")
def get_node(node_id: str, session: SessionDep) -> NodeOut:
    return nodes.to_out(nodes.get_node(session, node_id))


@router.put("/{node_id}")
def update_node(
    node_id: str, data: NodeUpdate, session: SessionDep, bus: BusDep, codec_of: CodecsDep
) -> NodeOut:
    node = nodes.update_node(session, node_id, data, codec_of)
    bus.sync(session)
    return nodes.to_out(node)


@router.delete("/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_node(node_id: str, session: SessionDep, bus: BusDep) -> None:
    """Refused while instances run on it (move or delete them first)."""
    nodes.delete_node(session, node_id)
    bus.sync(session)


@router.get("/{node_id}/instances")
def list_node_instances(node_id: str, session: SessionDep) -> list[InstanceOut]:
    nodes.get_node(session, node_id)
    return [instances.to_out(i) for i in nodes.node_instances(session, node_id)]


# --- configuration ------------------------------------------------------------


@router.get(
    "/{node_id}/config",
    response_model=None,
    responses={200: {"model": NodeConfig}, 304: {"description": "Not modified"}},
)
def get_node_config(
    node_id: str,
    session: SessionDep,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Configuration of the node: its enabled instances, each with its
    configuration and version. Send If-None-Match with the last ETag to get
    304 if unchanged."""
    node_config = config.build_node_config(session, node_id)
    etag = f'"{node_config.version}"'
    if if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    return JSONResponse(node_config.model_dump(), headers={"ETag": etag})


# --- status (heartbeat) -------------------------------------------------------


@router.post("/{node_id}/status", status_code=status.HTTP_204_NO_CONTENT)
def post_status(
    node_id: str, data: NodeStatusIn, session: SessionDep, collector: CollectorDep
) -> None:
    """Sent by the agent every few seconds: node figures, its instances, its
    catalog, and the MediaMTX it reads (SRT statistics)."""
    heartbeat.record_status(session, node_id, data, collector=collector)


@router.get("/{node_id}/status")
def get_status(node_id: str, session: SessionDep, settings: SettingsDep) -> NodeStatusOut:
    """Online if the last status is recent; config_up_to_date compares versions."""
    node = nodes.get_node(session, node_id)
    return heartbeat.node_status(session, node, settings.online_timeout_s)


@router.get("/{node_id}/catalog")
def get_catalog(node_id: str, session: SessionDep) -> NodeCatalogOut | None:
    """Last catalog the node reported (adapters, drivers, inputs, gamepads); null if none yet."""
    return catalog.node_catalog(session, node_id)


@router.get("/{node_id}/metrics")
def get_metrics(
    node_id: str,
    request: Request,
    session: SessionDep,
    since: datetime | None = None,
    until: datetime | None = None,
    points: Annotated[int, Query(ge=10, le=5000)] = node_metrics.DEFAULT_POINTS,
) -> NodeMetricsSeries:
    """System figures of the node over a period (default: since the Core
    started): CPU, load, frequency, temperature, power flags, memory, CMA,
    disk, processes, network per interface, and frame rate per source."""
    nodes.get_node(session, node_id)
    start = since.timestamp() if since else request.app.state.started_at
    return node_metrics.series(
        session, node_id, start, until.timestamp() if until else None, points
    )


# --- events (SSE) -------------------------------------------------------------


def existing_node(node_id: str, session: SessionDep) -> str:
    """Check the node before the stream starts, so an unknown id gives 404."""
    return nodes.get_node(session, node_id).id


@router.get("/{node_id}/events", response_class=EventSourceResponse)
async def node_events(
    node_id: Annotated[str, Depends(existing_node)], request: Request, bus: BusDep
) -> AsyncIterator[ServerSentEvent]:
    """Permanent event stream for a node: first 'state', then 'config_changed',
    'select' (with its instance), 'tally' and 'umd' as they happen.
    Keep-alive comments are sent when idle. The stream ends when the Core
    shuts down; the agent then reconnects."""
    queue = bus.subscribe(node_id)
    try:
        # Subscribed first, then read the state: no change can fall in between.
        session_factory: sessionmaker[Session] = request.app.state.session_factory

        def read_state() -> events.Event:
            with session_factory() as session:
                return events.node_state(session, node_id).as_event()

        first = await run_in_threadpool(read_state)
        yield ServerSentEvent(event=first.name, data=first.data)
        while True:
            event = await queue.get()
            if event is None:  # the Core is shutting down
                return
            yield ServerSentEvent(event=event.name, data=event.data)
    finally:
        bus.unsubscribe(node_id, queue)
