import pytest
from conftest import add_node_instance, node_status

INSTANCE = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 2}
VIEW = {"decode": True, "view": True}


@pytest.fixture
def setup(client):
    """Instance with 2 outputs; cam1..cam3 viewable, cam4 decoded only, cam5 no right."""
    add_node_instance(client, INSTANCE)
    for n in range(1, 6):
        client.post(
            "/api/sources",
            json={"id": f"cam{n}", "label": f"CAM {n}", "media": {"srt_url": "srt://m"}},
        )
    for n in range(1, 4):
        put_right(client, f"cam{n}", n, **VIEW)
    put_right(client, "cam4", 4, decode=True)
    return client


def put_right(client, source_id: str, position: int, **levels):
    body = {"position": position, **levels}
    return client.put(f"/api/instances/panelTest/rights/{source_id}", json=body)


def select(client, output: int, source_id: str):
    url = f"/api/instances/panelTest/outputs/{output}/selection"
    return client.put(url, json={"source_id": source_id})


def outputs(client) -> list:
    return client.get("/api/instances/panelTest/outputs").json()


def test_outputs_start_empty(setup):
    assert outputs(setup) == [
        {"output": 1, "source_id": None},
        {"output": 2, "source_id": None},
    ]


def test_select_source_on_each_output(setup):
    assert select(setup, 1, "cam2").json() == {"output": 1, "source_id": "cam2"}
    select(setup, 2, "cam3")
    select(setup, 1, "cam1")

    assert outputs(setup) == [
        {"output": 1, "source_id": "cam1"},
        {"output": 2, "source_id": "cam3"},
    ]


def test_select_requires_view_right(setup):
    assert select(setup, 1, "cam4").status_code == 409  # decode only
    assert select(setup, 1, "cam5").status_code == 409  # no right


def test_select_unknown_things(setup):
    assert select(setup, 3, "cam1").status_code == 404  # no output 3
    assert select(setup, 0, "cam1").status_code == 404
    assert select(setup, 1, "nope").status_code == 404
    url = "/api/instances/nope/outputs/1/selection"
    assert setup.put(url, json={"source_id": "cam1"}).status_code == 404


def test_selection_is_not_part_of_config_version(setup):
    before = setup.get("/api/nodes/panelTest/config").json()["version"]

    select(setup, 1, "cam2")

    assert setup.get("/api/nodes/panelTest/config").json()["version"] == before


@pytest.mark.parametrize(
    "remove",
    [
        lambda c: put_right(c, "cam2", 2, decode=True),  # view removed
        lambda c: c.delete("/api/instances/panelTest/rights/cam2"),
        lambda c: c.delete("/api/sources/cam2"),
    ],
)
def test_losing_the_view_right_clears_the_selection(setup, remove):
    select(setup, 1, "cam2")
    select(setup, 2, "cam3")

    remove(setup)

    assert outputs(setup) == [
        {"output": 1, "source_id": None},
        {"output": 2, "source_id": "cam3"},
    ]


def test_removing_an_output_clears_its_selection(setup):
    select(setup, 2, "cam3")

    update = {"label": "Cadreur 1", "node_id": "panelTest"}
    assert setup.put("/api/instances/panelTest", json={**update, "outputs": 1}).status_code == 200
    assert setup.put("/api/instances/panelTest", json={**update, "outputs": 2}).status_code == 200

    assert outputs(setup)[1] == {"output": 2, "source_id": None}


# Output state of an instance that is offline (or never seen).
NOTHING_REPORTED = {"connected": None, "screen": None, "shown": None}


IDLE_123 = {"cam1": "idle", "cam2": "idle", "cam3": "idle"}


def test_matrix(setup):
    add_node_instance(setup, {"id": "other", "label": "Cadreur 2"})
    select(setup, 2, "cam3")

    matrix = setup.get("/api/matrix").json()

    assert [s["source_id"] for s in matrix["sources"]] == ["cam1", "cam2", "cam3", "cam4", "cam5"]
    assert matrix["destinations"] == [
        {
            "instance_id": "panelTest",
            "instance_label": "Cadreur 1",
            "output": 1,
            "selected": None,
            "allowed": ["cam1", "cam2", "cam3"],
            "online": False,
            **NOTHING_REPORTED,
            "cells": {**IDLE_123, "cam4": "forbidden", "cam5": "forbidden"},
        },
        {
            "instance_id": "panelTest",
            "instance_label": "Cadreur 1",
            "output": 2,
            "selected": "cam3",
            "allowed": ["cam1", "cam2", "cam3"],
            "online": False,
            **NOTHING_REPORTED,
            # Asked, never acknowledged (instance offline): stays pending.
            "cells": {**IDLE_123, "cam3": "pending", "cam4": "forbidden", "cam5": "forbidden"},
        },
        {
            "instance_id": "other",
            "instance_label": "Cadreur 2",
            "output": 1,
            "selected": None,
            "allowed": [],
            "online": False,
            **NOTHING_REPORTED,
            "cells": {f"cam{n}": "forbidden" for n in range(1, 6)},
        },
    ]


# --- colours of the matrix (cell states) --------------------------------------------


def report(client, shown: str | None, decoded: dict[str, str], output: int = 1):
    """Status of panelTest: `shown` on `output`, `decoded` = {source: player state}."""
    body = {
        "agent_version": "0.1.0",
        "player": {
            "running": True,
            "sources": [{"source_id": s, "state": state} for s, state in decoded.items()],
            "outputs": [{"output": output, "connected": True, "shown_source": shown}],
        },
    }
    sent = node_status("panelTest", body)
    assert client.post("/api/nodes/panelTest/status", json=sent).status_code == 204


def cells(client, output: int = 1) -> dict[str, str]:
    for dest in client.get("/api/matrix").json()["destinations"]:
        if dest["instance_id"] == "panelTest" and dest["output"] == output:
            return dest["cells"]
    raise AssertionError("no such destination")


def test_cells_follow_what_the_instance_reports(setup):
    # cam1 shown, cam2 decoded with pictures, cam3 decoded without signal.
    report(setup, "cam1", {"cam1": "streaming", "cam2": "streaming", "cam3": "waiting"})

    assert cells(setup) == {
        "cam1": "shown",
        "cam2": "ready",
        "cam3": "no_signal",
        "cam4": "forbidden",  # decode right only: cannot be shown
        "cam5": "forbidden",
    }


def test_asked_source_is_pending_until_the_instance_shows_it(setup):
    report(setup, "cam1", {"cam1": "streaming", "cam2": "streaming"})
    select(setup, 1, "cam2")

    assert cells(setup)["cam2"] == "pending"
    assert cells(setup)["cam1"] == "shown"  # still on the screen

    report(setup, "cam2", {"cam1": "streaming", "cam2": "streaming"})

    assert cells(setup)["cam2"] == "shown"
    assert cells(setup)["cam1"] == "ready"


def test_allowed_source_not_decoded_is_idle(setup):
    report(setup, "cam1", {"cam1": "streaming"})  # cam2, cam3 beyond the inputs

    assert cells(setup)["cam2"] == "idle" and cells(setup)["cam3"] == "idle"


STREAM = {"a": "streaming"}


@pytest.mark.parametrize(
    ("allowed", "selected", "shown", "decoded", "expected"),
    [
        (True, "a", "a", {}, "shown"),
        (False, None, "a", {}, "shown"),  # what is on screen always shows
        (True, "a", "b", STREAM, "pending"),
        (True, "a", None, {}, "pending"),  # instance offline: stays pending
        (True, None, None, STREAM, "ready"),
        (True, None, None, {"a": "connecting"}, "no_signal"),
        (True, None, None, {"a": None}, "no_signal"),
        (True, None, None, {}, "idle"),
        (False, None, None, STREAM, "forbidden"),
    ],
)
def test_cell_state_priority(allowed, selected, shown, decoded, expected):
    from osmiracore.services.selection import cell_state

    state = cell_state("a", allowed=allowed, selected=selected, shown=shown, decoded=decoded)

    assert state == expected
