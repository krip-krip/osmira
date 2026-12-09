"""SSE stream /api/nodes/{id}/events.

Each test only reads events it knows were published: reading one more would
block (the stream only ends at shutdown). The CI job has a timeout as a safety net.
"""

import json
import signal
from collections.abc import Iterator

import pytest
from conftest import add_node_instance

from osmiracore.main import close_on_signals

URL = "/api/nodes/panelTest/events"


class EventReader:
    def __init__(self, lines: Iterator[str]) -> None:
        self._lines = lines

    def next(self) -> tuple[str, dict]:
        """Next event as (name, data), skipping keep-alive comments."""
        name, data = "", None
        for line in self._lines:
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
            elif line == "" and data is not None:
                return name, data
        raise AssertionError("stream closed")

    def ends(self) -> bool:
        """True when the stream ends with no further event."""
        for line in self._lines:
            if line.startswith("event: "):
                return False
        return True


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    add_node_instance(client, {"id": "other", "label": "Cadreur 2"})
    for n in (1, 2):
        client.post(
            "/api/sources",
            json={"id": f"cam{n}", "label": f"CAM {n}", "media": {"srt_url": "srt://m"}},
        )
    client.put(
        "/api/instances/panelTest/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )
    return client


def config_version(client) -> str:
    return client.get("/api/nodes/panelTest/config").json()["version"]


def select(client, source_id: str, instance: str = "panelTest"):
    url = f"/api/instances/{instance}/outputs/1/selection"
    assert client.put(url, json={"source_id": source_id}).status_code == 200


def test_unknown_instance_is_404(client):
    assert client.get("/api/nodes/nope/events").status_code == 404


def test_first_event_is_the_current_state(setup):
    select(setup, "cam1")

    with setup.stream("GET", URL) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        name, data = EventReader(response.iter_lines()).next()

    assert name == "state"
    assert data == {
        "config_version": config_version(setup),
        "sources": [{"source_id": "cam1", "tally": "off", "umd": "CAM 1"}],
        "instances": {"panelTest": {"selections": [{"output": 1, "source_id": "cam1"}]}},
    }


def test_select_event(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        select(setup, "cam1")

        assert events.next() == (
            "select",
            {"instance": "panelTest", "output": 1, "source_id": "cam1"},
        )


def test_config_changed_event(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.put(
            "/api/instances/panelTest/rights/cam2",
            json={"position": 2, "decode": True, "view": True},
        )

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )


def test_deleting_the_shown_source_sends_both_events(setup):
    select(setup, "cam1")
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.delete("/api/sources/cam1")

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )
        assert events.next() == (
            "select",
            {"instance": "panelTest", "output": 1, "source_id": None},
        )


def test_other_nodes_changes_are_not_sent(setup):
    setup.put(
        "/api/instances/other/rights/cam2", json={"position": 1, "decode": True, "view": True}
    )
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        select(setup, "cam2", instance="other")
        setup.put("/api/sources/cam2", json={"label": "RENAMED", "media": {"srt_url": "srt://m"}})
        select(setup, "cam1")

        # The first event received is the one about this node.
        assert events.next() == (
            "select",
            {"instance": "panelTest", "output": 1, "source_id": "cam1"},
        )


def test_no_event_when_nothing_changes(setup):
    select(setup, "cam1")
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        select(setup, "cam1")  # same source again: no event
        setup.put(
            "/api/instances/panelTest", json={"label": "Cadreur 1", "node_id": "panelTest"}
        )  # no real change
        setup.put("/api/instances/panelTest", json={"label": "Renamed", "node_id": "panelTest"})

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )


def test_close_ends_the_stream(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.app.state.bus.close()  # what a shutdown signal does

        assert events.ends()


def test_stream_opened_after_close_ends_at_once(setup):
    setup.app.state.bus.close()
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        assert events.next()[0] == "state"
        assert events.ends()


def test_shutdown_signal_closes_then_calls_the_previous_handler():
    calls: list[str] = []
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        # Stands for uvicorn's handler, installed before the application starts.
        signal.signal(signal.SIGTERM, lambda signum, frame: calls.append("previous"))
        close_on_signals(lambda: calls.append("close"))

        signal.raise_signal(signal.SIGTERM)

        assert calls == ["close", "previous"]
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)


def test_one_stream_per_node_with_each_instance(setup):
    """Two instances on one node: one stream, events name their instance."""
    setup.put("/api/nodes/panelTest", json={"label": "Pi", "outputs": 2})
    body = {"id": "cam-op2", "label": "Cadreur 3", "node_id": "panelTest"}
    assert setup.post("/api/instances", json=body).status_code == 201
    setup.put(
        "/api/instances/cam-op2/rights/cam2", json={"position": 1, "decode": True, "view": True}
    )
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        name, data = events.next()
        assert set(data["instances"]) == {"cam-op2", "panelTest"}
        assert [s["source_id"] for s in data["sources"]] == ["cam1", "cam2"]  # instances by label

        select(setup, "cam2", instance="cam-op2")

        assert events.next() == (
            "select",
            {"instance": "cam-op2", "output": 1, "source_id": "cam2"},
        )
