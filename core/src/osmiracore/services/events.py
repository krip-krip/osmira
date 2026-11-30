"""Events pushed to the nodes over SSE (ADR 0005, ADR 0019): one stream per node.

The bus keeps, for each node, the last state it announced (config versions,
selected source per instance output, tally and UMD text of the sources it
decodes).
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

from osmiracore.services import config, instances, nodes, selection, tally


@dataclass(frozen=True)
class Event:
    name: str  # "state" | "config_changed" | "select" | "tally" | "umd"
    data: dict[str, object]


@dataclass(frozen=True)
class NodeState:
    config_version: str
    # instance id -> version of its configuration (enabled instances)
    instance_versions: dict[str, str] = field(default_factory=dict)
    # instance id -> {output number -> source id (None: nothing chosen by the Core)}
    selections: dict[str, dict[int, str | None]] = field(default_factory=dict)
    # source id -> tally and UMD text, for the sources the node decodes
    sources: dict[str, tally.Shown] = field(default_factory=dict)

    def as_event(self) -> Event:
        return Event(
            "state",
            {
                "config_version": self.config_version,
                "sources": [
                    {"source_id": c, "tally": s.tally, "umd": s.umd_text}
                    for c, s in self.sources.items()
                ],
                "instances": {
                    instance_id: {
                        "selections": [
                            {"output": o, "source_id": c} for o, c in sorted(outputs.items())
                        ]
                    }
                    for instance_id, outputs in self.selections.items()
                },
            },
        )


def node_state(session: Session, node_id: str) -> NodeState:
    node_config = config.build_node_config(session, node_id)
    selections = {
        item.id: {
            s.output: s.source_id
            for s in selection.output_selections(session, instances.get_instance(session, item.id))
        }
        for item in node_config.instances
    }
    return NodeState(
        config_version=node_config.version,
        instance_versions={item.id: item.version for item in node_config.instances},
        selections=selections,
        sources=tally.node_sources(session, node_id),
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
        self._states: dict[str, NodeState] = {}
        self._closed = False

    def subscribe(self, node_id: str) -> asyncio.Queue[Event | None]:
        queue: asyncio.Queue[Event | None] = asyncio.Queue()
        with self._lock:
            if self._closed:
                queue.put_nowait(None)  # shutting down: end at once
            self._queues.setdefault(node_id, set()).add(queue)
        return queue

    def unsubscribe(self, node_id: str, queue: asyncio.Queue[Event | None]) -> None:
        with self._lock:
            self._queues.get(node_id, set()).discard(queue)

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
        """Publish what changed since the last sync, for every node."""
        with self._lock:
            current = {n.id: node_state(session, n.id) for n in nodes.list_nodes(session)}
            for node_id, new in current.items():
                old = self._states.get(node_id)
                if old is None:
                    continue  # new node: clients get the full state on connect
                if new.config_version != old.config_version:
                    changed = sorted(
                        i
                        for i in new.instance_versions.keys() | old.instance_versions.keys()
                        if new.instance_versions.get(i) != old.instance_versions.get(i)
                    )
                    self._publish(
                        node_id,
                        Event(
                            "config_changed",
                            {"version": new.config_version, "instances": changed},
                        ),
                    )
                for instance_id, outputs in new.selections.items():
                    before = old.selections.get(instance_id, {})
                    for output in sorted(outputs.keys() | before.keys()):
                        source_id = outputs.get(output)
                        if source_id != before.get(output) and output in outputs:
                            self._publish(
                                node_id,
                                Event(
                                    "select",
                                    {
                                        "instance": instance_id,
                                        "output": output,
                                        "source_id": source_id,
                                    },
                                ),
                            )
                for source_id, shown in new.sources.items():
                    # A source new to the node starts as its config says:
                    # tally off, its label on the UMD.
                    before_shown = old.sources.get(source_id) or tally.Shown(
                        "off", shown.label, shown.label
                    )
                    if shown.tally != before_shown.tally:
                        self._publish(
                            node_id,
                            Event("tally", {"source_id": source_id, "tally": shown.tally}),
                        )
                    if shown.umd_text != before_shown.umd_text:
                        self._publish(
                            node_id,
                            Event("umd", {"source_id": source_id, "text": shown.umd_text}),
                        )
            self._states = current

    def _publish(self, node_id: str, event: Event) -> None:
        for queue in self._queues.get(node_id, set()):
            self._loop.call_soon_threadsafe(queue.put_nowait, event)
