"""Tally and UMD: /api/tally, /api/umd and their SSE events."""

import pytest
from conftest import add_node_instance
from test_events import URL, EventReader, config_version


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    add_node_instance(client, {"id": "other", "label": "Cadreur 2"})
    for n in (1, 2, 3):
        client.post(
            "/api/sources",
            json={"id": f"cam{n}", "label": f"CAM {n}", "media": {"srt_url": "srt://m"}},
        )
    for n in (1, 2):
        client.put(
            f"/api/instances/panelTest/rights/cam{n}",
            json={"position": n, "decode": True, "view": True},
        )
    return client


def tally(client, source_id: str, value: str):
    return client.post("/api/tally", json={"source_id": source_id, "tally": value})


def umd(client, source_id: str, text: str | None):
    return client.post("/api/umd", json={"source_id": source_id, "text": text})


# --- API -------------------------------------------------------------------------


def test_default_state_is_off_with_the_label(setup):
    states = setup.get("/api/tally").json()

    assert [s["source_id"] for s in states] == ["cam1", "cam2", "cam3"]
    assert states[0] == {
        "source_id": "cam1",
        "label": "CAM 1",
        "tally": "off",
        "umd": None,
        "umd_text": "CAM 1",
    }


def test_set_tally(setup):
    response = tally(setup, "cam1", "pgm")

    assert response.status_code == 200
    assert response.json()["tally"] == "pgm"
    assert setup.get("/api/tally").json()[0]["tally"] == "pgm"


def test_several_sources_may_be_on_pgm(setup):
    tally(setup, "cam1", "pgm")
    tally(setup, "cam2", "pgm")

    assert [s["tally"] for s in setup.get("/api/tally").json()] == ["pgm", "pgm", "off"]


def test_bad_tally_and_unknown_source(setup):
    assert tally(setup, "cam1", "red").status_code == 422
    assert tally(setup, "nope", "pgm").status_code == 404
    assert umd(setup, "nope", "X").status_code == 404


def test_umd_forced_then_back_to_the_label(setup):
    forced = umd(setup, "cam1", "  PLATEAU LARGE ").json()
    assert (forced["umd"], forced["umd_text"]) == ("PLATEAU LARGE", "PLATEAU LARGE")

    for empty in ("", "   ", None):
        back = umd(setup, "cam1", empty).json()
        assert (back["umd"], back["umd_text"]) == (None, "CAM 1")


def test_umd_is_one_line_and_short(setup):
    assert umd(setup, "cam1", "TWO\nLINES").status_code == 422
    assert umd(setup, "cam1", "X" * 65).status_code == 422
    assert umd(setup, "cam1", "CAM 3 été").status_code == 200


def test_state_is_deleted_with_the_source(setup):
    tally(setup, "cam1", "pgm")
    setup.delete("/api/sources/cam1")
    setup.post("/api/sources", json={"id": "cam1", "label": "NEW", "media": {"srt_url": "srt://m"}})

    assert setup.get("/api/tally").json()[0]["tally"] == "off"


def test_tally_does_not_change_the_config_version(setup):
    before = config_version(setup)
    tally(setup, "cam1", "pgm")
    umd(setup, "cam1", "WIDE")

    assert config_version(setup) == before


# --- SSE -------------------------------------------------------------------------


def test_state_event_carries_tally_and_umd(setup):
    tally(setup, "cam2", "pvw")
    umd(setup, "cam2", "WIDE")
    tally(setup, "cam3", "pgm")  # not decoded by panelTest: not sent

    with setup.stream("GET", URL) as response:
        name, data = EventReader(response.iter_lines()).next()

    assert name == "state"
    assert data["sources"] == [
        {"source_id": "cam1", "tally": "off", "umd": "CAM 1"},
        {"source_id": "cam2", "tally": "pvw", "umd": "WIDE"},
    ]


def test_tally_and_umd_events(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        tally(setup, "cam1", "pgm")
        umd(setup, "cam1", "WIDE")
        umd(setup, "cam1", "")

        assert events.next() == ("tally", {"source_id": "cam1", "tally": "pgm"})
        assert events.next() == ("umd", {"source_id": "cam1", "text": "WIDE"})
        assert events.next() == ("umd", {"source_id": "cam1", "text": "CAM 1"})


def test_no_event_for_other_sources_or_no_change(setup):
    tally(setup, "cam1", "pgm")
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        tally(setup, "cam3", "pgm")  # not decoded by panelTest
        tally(setup, "cam1", "pgm")  # unchanged
        tally(setup, "cam2", "pvw")

        assert events.next() == ("tally", {"source_id": "cam2", "tally": "pvw"})


def test_renaming_a_source_updates_its_umd(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.put("/api/sources/cam1", json={"label": "RENAMED", "media": {"srt_url": "srt://m"}})

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )
        assert events.next() == ("umd", {"source_id": "cam1", "text": "RENAMED"})


def test_a_source_new_to_the_instance_gets_its_tally_and_forced_umd(setup):
    tally(setup, "cam3", "pgm")
    umd(setup, "cam3", "WIDE")
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.put(
            "/api/instances/panelTest/rights/cam3",
            json={"position": 3, "decode": True, "view": True},
        )

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )
        assert events.next() == ("tally", {"source_id": "cam3", "tally": "pgm"})
        assert events.next() == ("umd", {"source_id": "cam3", "text": "WIDE"})


def test_a_new_source_left_at_default_sends_only_the_config(setup):
    with setup.stream("GET", URL) as response:
        events = EventReader(response.iter_lines())
        events.next()  # state

        setup.put(
            "/api/instances/panelTest/rights/cam3",
            json={"position": 3, "decode": True, "view": True},
        )
        tally(setup, "cam1", "pvw")  # next event must be this one

        assert events.next() == (
            "config_changed",
            {"version": config_version(setup), "instances": ["panelTest"]},
        )
        assert events.next() == ("tally", {"source_id": "cam1", "tally": "pvw"})
