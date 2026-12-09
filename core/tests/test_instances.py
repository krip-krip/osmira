"""Nodes and instances (ADR 0019): CRUD, capacities, rights of an instance."""

import re

import pytest
from conftest import instance_config

NODE = {"id": "panelTest", "label": "Pi régie 1", "max_decoders": 4, "outputs": 2}
INSTANCE = {
    "id": "cam-op1",
    "label": "Cadreur 1",
    "node_id": "panelTest",
    "module": "osmiracam",
    "outputs": 1,
    "enabled": True,
    "settings": {},
}
FULL = {"decode": True, "view": True, "control": True}


def source(source_id: str) -> dict:
    return {"id": source_id, "label": source_id.upper(), "media": {"srt_url": "srt://mediamtx"}}


@pytest.fixture
def setup(client):
    """A node, an instance on it and five sources, no rights yet."""
    client.post("/api/nodes", json=NODE)
    client.post("/api/instances", json=INSTANCE)
    for n in range(1, 6):
        client.post("/api/sources", json=source(f"cam{n}"))
    return client


def put_right(client, source_id: str, position: int, **levels):
    body = {"position": position, **levels}
    return client.put(f"/api/instances/cam-op1/rights/{source_id}", json=body)


# --- nodes --------------------------------------------------------------------


def test_node_crud(client):
    assert client.post("/api/nodes", json=NODE).status_code == 201
    assert client.post("/api/nodes", json=NODE).status_code == 409
    assert client.get("/api/nodes").json() == [{**NODE, "max_h264_decoders": 1}]

    updated = client.put("/api/nodes/panelTest", json={"label": "Pi 2"}).json()
    assert updated == {**NODE, "label": "Pi 2", "outputs": 1, "max_h264_decoders": 1}  # defaults

    assert client.delete("/api/nodes/panelTest").status_code == 204
    assert client.get("/api/nodes/panelTest").status_code == 404


def test_node_with_instances_cannot_be_deleted(setup):
    response = setup.delete("/api/nodes/panelTest")

    assert response.status_code == 409
    assert "Cadreur 1" in response.json()["detail"]  # labels, not ids
    assert [i["id"] for i in setup.get("/api/nodes/panelTest/instances").json()] == ["cam-op1"]


def test_node_invalid_data(client):
    assert client.post("/api/nodes", json={**NODE, "id": "panel test"}).status_code == 422
    assert client.post("/api/nodes", json={**NODE, "max_decoders": -1}).status_code == 422


# --- instances ---------------------------------------------------------------


def test_instance_crud(client):
    client.post("/api/nodes", json=NODE)
    assert client.post("/api/instances", json=INSTANCE).status_code == 201
    assert client.post("/api/instances", json=INSTANCE).status_code == 409
    assert client.get("/api/instances").json() == [INSTANCE]

    body = {"label": "Cadreur 2", "node_id": "panelTest", "enabled": False}
    updated = client.put("/api/instances/cam-op1", json=body).json()
    assert updated == {**INSTANCE, "label": "Cadreur 2", "enabled": False}

    assert client.delete("/api/instances/cam-op1").status_code == 204
    assert client.get("/api/instances/cam-op1").status_code == 404


def test_instance_invalid_data(client):
    client.post("/api/nodes", json=NODE)
    assert client.post("/api/instances", json={**INSTANCE, "id": "cam op"}).status_code == 422
    assert client.post("/api/instances", json={**INSTANCE, "module": "nope"}).status_code == 422
    assert client.post("/api/instances", json={**INSTANCE, "node_id": "nope"}).status_code == 404


def test_instance_id_is_unique_across_nodes(setup):
    setup.post("/api/nodes", json={**NODE, "id": "other"})

    again = setup.post("/api/instances", json={**INSTANCE, "node_id": "other"})

    assert again.status_code == 409


def test_moving_an_instance_is_not_limited_by_decoders(setup):
    """ADR 0022: an instance decodes a window of its sources."""
    for n in range(1, 4):
        put_right(setup, f"cam{n}", n, decode=True)
    setup.post("/api/nodes", json={**NODE, "id": "small", "label": "Small", "max_decoders": 2})

    moved = setup.put("/api/instances/cam-op1", json={"label": "Cadreur 1", "node_id": "small"})

    assert moved.status_code == 200


def test_instance_id_is_generated_when_absent(setup):
    body = {key: value for key, value in INSTANCE.items() if key != "id"}

    response = setup.post("/api/instances", json={**body, "label": "Cadreur 2"})

    assert response.status_code == 201
    assert re.fullmatch(r"ins-[23456789abcdefghjkmnpqrstuvwxyz]{6}", response.json()["id"])


def test_instance_duplicate_label_is_a_conflict(setup):
    body = {**INSTANCE, "id": "cam-op2", "label": "cadreur 1"}

    response = setup.post("/api/instances", json=body)

    assert response.status_code == 409
    assert "already used" in response.json()["detail"]


def test_instance_label_change_keeps_id_and_rights(setup):
    put_right(setup, "cam1", 1, **FULL)
    body = {key: value for key, value in INSTANCE.items() if key != "id"}

    response = setup.put("/api/instances/cam-op1", json={**body, "label": "Plateau"})

    assert response.json()["id"] == "cam-op1"
    rights = setup.get("/api/instances/cam-op1/rights").json()
    assert [r["source_id"] for r in rights] == ["cam1"]


# --- rights -----------------------------------------------------------------


def test_set_and_list_rights_sorted_by_position(setup):
    put_right(setup, "cam2", 2, **FULL)
    put_right(setup, "cam1", 1, decode=True, view=True)

    rights = setup.get("/api/instances/cam-op1/rights").json()

    assert [r["source_id"] for r in rights] == ["cam1", "cam2"]
    assert rights[0] == {
        "source_id": "cam1",
        "position": 1,
        "decode": True,
        "view": True,
        "control": False,
    }


def test_put_replaces_existing_right(setup):
    put_right(setup, "cam1", 1, **FULL)

    response = put_right(setup, "cam1", 3, decode=True)

    assert response.status_code == 200
    rights = setup.get("/api/instances/cam-op1/rights").json()
    assert rights == [
        {"source_id": "cam1", "position": 3, "decode": True, "view": False, "control": False}
    ]


@pytest.mark.parametrize(
    "levels",
    [{"view": True}, {"view": True, "control": True}],
)
def test_view_requires_decode(setup, levels):
    assert put_right(setup, "cam1", 1, **levels).status_code == 422


@pytest.mark.parametrize("levels", [{"control": True}, {"decode": True, "control": True}])
def test_control_stands_alone(setup, levels):
    """ADR 0021: control can be set ahead, before the source may be shown."""
    assert put_right(setup, "cam1", 1, **levels).status_code == 200


def test_control_alone_is_not_sent_to_the_node(setup):
    """Set ahead, control acts only once the source is decoded and shown."""
    put_right(setup, "cam1", 1, **FULL)
    put_right(setup, "cam2", 2, control=True)

    config = instance_config(setup.get("/api/nodes/panelTest/config").json())

    assert [c["id"] for c in config["sources"]] == ["cam1"]


def test_position_is_unique_per_instance(setup):
    put_right(setup, "cam1", 1, decode=True)

    response = put_right(setup, "cam2", 1, decode=True)

    assert response.status_code == 409
    assert "cam1" in response.json()["detail"]


def test_rights_are_not_limited_by_decoders(setup):
    for n in range(1, 6):
        assert put_right(setup, f"cam{n}", n, **FULL).status_code == 200


def test_capacity_can_be_lowered_whatever_the_rights(setup):
    for n in range(1, 4):
        put_right(setup, f"cam{n}", n, decode=True)

    lowered = {"label": "Pi", "max_decoders": 2, "outputs": 2}
    assert setup.put("/api/nodes/panelTest", json=lowered).status_code == 200


def test_unknown_instance_or_source_is_404(setup):
    assert put_right(setup, "nope", 1, decode=True).status_code == 404
    assert setup.put("/api/instances/nope/rights/cam1", json={"position": 1}).status_code == 404
    assert setup.get("/api/instances/nope/rights").status_code == 404
    assert setup.delete("/api/instances/cam-op1/rights/cam1").status_code == 404


def test_delete_right(setup):
    put_right(setup, "cam1", 1, decode=True)

    assert setup.delete("/api/instances/cam-op1/rights/cam1").status_code == 204
    assert setup.get("/api/instances/cam-op1/rights").json() == []


def test_deleting_a_source_removes_its_rights(setup):
    put_right(setup, "cam1", 1, decode=True)
    put_right(setup, "cam2", 2, decode=True)

    setup.delete("/api/sources/cam1")

    rights = setup.get("/api/instances/cam-op1/rights").json()
    assert [r["source_id"] for r in rights] == ["cam2"]


def test_deleting_an_instance_removes_its_rights(setup):
    put_right(setup, "cam1", 1, decode=True)
    setup.delete("/api/instances/cam-op1")

    setup.post("/api/instances", json=INSTANCE)

    assert setup.get("/api/instances/cam-op1/rights").json() == []
