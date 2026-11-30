"""Events pushed to stations over SSE (ADR 0005).

The bus keeps, for each station, the last state it announced (config version,
selected source per output, tally and UMD text of the sources it decodes).
After every change in the database, `sync` recomputes these states and
publishes only what changed. Cascades (a deleted source, a removed right...)
are thus announced without special cases.

At shutdown, `close` ends every stream: uvicorn waits for open requests to
finish before it stops the application, so streams must end by themselves.
"""

import asyncio
import threading
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from osmiracore.services import config, selection, stations, tally


@dataclass(frozen=True)
class Event:
    name: str  # "state" | "config_changed" | "select" | "tally" | "umd"
    data: dict[str, object]


@dataclass(frozen=True)
class StationState:
    config_version: str
    # output number -> source id (None: nothing chosen by the Core)
    selections: dict[int, str | None] = field(default_factory=dict)
    # source id -> tally and UMD text, for the sources the station decodes
    sources: dict[str, tally.Shown] = field(default_factory=dict)

    def as_event(self) -> Event:
        return Event(
            "state",
            {
                "config_version": self.config_version,
                "selections": [
                    {"output": o, "source_id": c} for o, c in sorted(self.selections.items())
                ],
                "sources": [
                    {"source_id": c, "tally": s.tally, "umd": s.umd_text}
                    for c, s in self.sources.items()
                ],
            },
        )


def station_state(session: Session, station_id: str) -> StationState:
    station = stations.get_station(session, station_id)
    return StationState(
        config_version=config.build_station_config(session, station_id).version,
        selections={s.output: s.source_id for s in selection.output_selections(session, station)},
        sources=tally.station_sources(session, station_id),
    )


class EventBus:
    """In-memory publish/subscribe, one queue per connected SSE client.

    Routes run in worker threads; queues belong to the event loop, so
    publishing goes through `call_soon_threadsafe`. A queue receives None
    when the bus is closed: the stream must then end.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._lock = threading.Lock()
        self._queues: dict[str, set[asyncio.Queue[Event | None]]] = {}
        self._states: dict[str, StationState] = {}
        self._closed = False

    def subscribe(self, station_id: str) -> asyncio.Queue[Event | None]:
        queue: asyncio.Queue[Event | None] = asyncio.Queue()
        with self._lock:
            if self._closed:
                queue.put_nowait(None)  # shutting down: end at once
            self._queues.setdefault(station_id, set()).add(queue)
        return queue

    def unsubscribe(self, station_id: str, queue: asyncio.Queue[Event | None]) -> None:
        with self._lock:
            self._queues.get(station_id, set()).discard(queue)

    def close(self) -> None:
        """End every stream, now and for later subscribers.

        Safe from a signal handler or any thread: no lock is taken here
        (the interrupted code may hold it), the work is done in the loop."""
        self._loop.call_soon_threadsafe(self._close_now)

    def _close_now(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for queues in self._queues.values():
                for queue in queues:
                    queue.put_nowait(None)

    def sync(self, session: Session) -> None:
        """Publish what changed since the last sync, for every station."""
        with self._lock:
            current = {s.id: station_state(session, s.id) for s in stations.list_stations(session)}
            for station_id, new in current.items():
                old = self._states.get(station_id)
                if old is None:
                    continue  # new station: clients get the full state on connect
                if new.config_version != old.config_version:
                    self._publish(
                        station_id, Event("config_changed", {"version": new.config_version})
                    )
                for output in sorted(new.selections.keys() | old.selections.keys()):
                    source_id = new.selections.get(output)
                    if source_id != old.selections.get(output) and output in new.selections:
                        self._publish(
                            station_id, Event("select", {"output": output, "source_id": source_id})
                        )
                for source_id, shown in new.sources.items():
                    # A source new to the station starts as its config says:
                    # tally off, its label on the UMD.
                    before = old.sources.get(source_id) or tally.Shown(
                        "off", shown.label, shown.label
                    )
                    if shown.tally != before.tally:
                        self._publish(
                            station_id,
                            Event("tally", {"source_id": source_id, "tally": shown.tally}),
                        )
                    if shown.umd_text != before.umd_text:
                        self._publish(
                            station_id,
                            Event("umd", {"source_id": source_id, "text": shown.umd_text}),
                        )
            self._states = current

    def _publish(self, station_id: str, event: Event) -> None:
        for queue in self._queues.get(station_id, set()):
            self._loop.call_soon_threadsafe(queue.put_nowait, event)
