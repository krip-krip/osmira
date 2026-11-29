"""/api/stations routes: stations, rights, configuration, selection, events."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy.orm import Session, sessionmaker

from osmiracore.api.deps import BusDep, SessionDep, SettingsDep
from osmiracore.schemas import (
    OutputSelection,
    RightIn,
    RightOut,
    SelectionIn,
    StationCatalogOut,
    StationConfig,
    StationControlIn,
    StationControlOut,
    StationCreate,
    StationMetricsSeries,
    StationOut,
    StationStatusIn,
    StationStatusOut,
    StationUpdate,
)
from osmiracore.services import (
    catalog,
    config,
    events,
    input_profiles,
    selection,
    station_metrics,
    stations,
)
from osmiracore.services import status as heartbeat

router = APIRouter(prefix="/api/stations", tags=["stations"])


@router.get("")
def list_stations(session: SessionDep) -> list[StationOut]:
    return [stations.to_out(s) for s in stations.list_stations(session)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_station(data: StationCreate, session: SessionDep, bus: BusDep) -> StationOut:
    station = stations.create_station(session, data)
    bus.sync(session)
    return stations.to_out(station)


@router.get("/{station_id}")
def get_station(station_id: str, session: SessionDep) -> StationOut:
    return stations.to_out(stations.get_station(session, station_id))


@router.put("/{station_id}")
def update_station(
    station_id: str, data: StationUpdate, session: SessionDep, bus: BusDep
) -> StationOut:
    station = stations.update_station(session, station_id, data)
    bus.sync(session)
    return stations.to_out(station)


@router.delete("/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_station(station_id: str, session: SessionDep, bus: BusDep) -> None:
    stations.delete_station(session, station_id)
    bus.sync(session)


# --- rights -------------------------------------------------------------------


@router.get("/{station_id}/rights")
def list_rights(station_id: str, session: SessionDep) -> list[RightOut]:
    return [stations.right_to_out(r) for r in stations.list_rights(session, station_id)]


@router.put("/{station_id}/rights/{source_id}")
def set_right(
    station_id: str, source_id: str, data: RightIn, session: SessionDep, bus: BusDep
) -> RightOut:
    right = stations.set_right(session, station_id, source_id, data)
    bus.sync(session)
    return stations.right_to_out(right)


@router.delete("/{station_id}/rights/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_right(station_id: str, source_id: str, session: SessionDep, bus: BusDep) -> None:
    stations.delete_right(session, station_id, source_id)
    bus.sync(session)


# --- gamepad settings -----------------------------------------------------------


@router.get("/{station_id}/control")
def get_control(station_id: str, session: SessionDep) -> StationControlOut:
    """Gamepad profile of the station (None: built-in) and the output it follows."""
    return input_profiles.get_station_control(session, station_id)


@router.put("/{station_id}/control")
def set_control(
    station_id: str, data: StationControlIn, session: SessionDep, bus: BusDep
) -> StationControlOut:
    result = input_profiles.set_station_control(session, station_id, data)
    bus.sync(session)
    return result


# --- configuration ------------------------------------------------------------


@router.get(
    "/{station_id}/config",
    response_model=None,
    responses={200: {"model": StationConfig}, 304: {"description": "Not modified"}},
)
def get_station_config(
    station_id: str,
    session: SessionDep,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Station configuration. Send If-None-Match with the last ETag to get 304 if unchanged."""
    station_config = config.build_station_config(session, station_id)
    etag = f'"{station_config.version}"'
    if if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    return JSONResponse(station_config.model_dump(), headers={"ETag": etag})


# --- selection (matrix) -------------------------------------------------------


@router.get("/{station_id}/outputs")
def list_outputs(station_id: str, session: SessionDep) -> list[OutputSelection]:
    station = stations.get_station(session, station_id)
    return selection.output_selections(session, station)


@router.put("/{station_id}/outputs/{output}/selection")
def set_selection(
    station_id: str, output: int, data: SelectionIn, session: SessionDep, bus: BusDep
) -> OutputSelection:
    """Show a source on a station output. The station needs the 'view' right on it."""
    selection.set_selection(session, station_id, output, data.source_id)
    bus.sync(session)
    return OutputSelection(output=output, source_id=data.source_id)


# --- status (heartbeat) -------------------------------------------------------


@router.post("/{station_id}/status", status_code=status.HTTP_204_NO_CONTENT)
def post_status(station_id: str, data: StationStatusIn, session: SessionDep) -> None:
    """Sent by the station every few seconds: what it runs and shows, its hardware."""
    heartbeat.record_status(session, station_id, data)


@router.get("/{station_id}/catalog")
def get_catalog(station_id: str, session: SessionDep) -> StationCatalogOut | None:
    """Last catalog the station reported (drivers, inputs, gamepads); null if none yet."""
    return catalog.station_catalog(session, station_id)


@router.get("/{station_id}/status")
def get_status(station_id: str, session: SessionDep, settings: SettingsDep) -> StationStatusOut:
    """Online if the last status is recent; config_up_to_date compares versions."""
    station = stations.get_station(session, station_id)
    return heartbeat.station_status(session, station, settings.online_timeout_s)


@router.get("/{station_id}/metrics")
def get_metrics(
    station_id: str,
    request: Request,
    session: SessionDep,
    since: datetime | None = None,
    until: datetime | None = None,
    points: Annotated[int, Query(ge=10, le=5000)] = station_metrics.DEFAULT_POINTS,
) -> StationMetricsSeries:
    """System figures of the station over a period (default: since the Core
    started): CPU, load, frequency, temperature, power flags, memory, CMA,
    disk, processes, network per interface, and frame rate per source."""
    stations.get_station(session, station_id)
    start = since.timestamp() if since else request.app.state.started_at
    return station_metrics.series(
        session, station_id, start, until.timestamp() if until else None, points
    )


# --- events (SSE) -------------------------------------------------------------


def existing_station(station_id: str, session: SessionDep) -> str:
    """Check the station before the stream starts, so an unknown id gives 404."""
    return stations.get_station(session, station_id).id


@router.get("/{station_id}/events", response_class=EventSourceResponse)
async def station_events(
    station_id: Annotated[str, Depends(existing_station)], request: Request, bus: BusDep
) -> AsyncIterator[ServerSentEvent]:
    """Permanent event stream for a station: first 'state', then 'select' and
    'config_changed' as they happen. Keep-alive comments are sent when idle.
    The stream ends when the Core shuts down; the station then reconnects."""
    queue = bus.subscribe(station_id)
    try:
        # Subscribed first, then read the state: no change can fall in between.
        session_factory: sessionmaker[Session] = request.app.state.session_factory

        def read_state() -> events.Event:
            with session_factory() as session:
                return events.station_state(session, station_id).as_event()

        first = await run_in_threadpool(read_state)
        yield ServerSentEvent(event=first.name, data=first.data)
        while True:
            event = await queue.get()
            if event is None:  # the Core is shutting down
                return
            yield ServerSentEvent(event=event.name, data=event.data)
    finally:
        bus.unsubscribe(station_id, queue)
