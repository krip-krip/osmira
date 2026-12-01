"""Nodes and instances (ADR 0019): CRUD, capacities, rights of an instance."""

import pytest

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
    assert "cam-op1" in response.json()["detail"]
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


def test_moving_an_instance_checks_the_new_node(setup):
    for n in range(1, 4):
        put_right(setup, f"cam{n}", n, decode=True)
    setup.post("/api/nodes", json={**NODE, "id": "small", "max_decoders": 2})

    moved = setup.put("/api/instances/cam-op1", json={"label": "Cadreur 1", "node_id": "small"})

    assert moved.status_code == 409
    assert "decodes 3" in moved.json()["detail"]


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
    [{"view": True}, {"decode": True, "control": True}, {"control": True}],
)
def test_levels_must_be_nested(setup, levels):
    # control implies view, view implies decode
    assert put_right(setup, "cam1", 1, **levels).status_code == 422


def test_position_is_unique_per_instance(setup):
    put_right(setup, "cam1", 1, decode=True)

    response = put_right(setup, "cam2", 1, decode=True)

    assert response.status_code == 409
    assert "cam1" in response.json()["detail"]


def test_decode_capacity_is_enforced(setup):
    for n in range(1, 5):
        assert put_right(setup, f"cam{n}", n, decode=True).status_code == 200

    assert put_right(setup, "cam5", 5, decode=True).status_code == 409
    # A right without decode does not count.
    assert put_right(setup, "cam5", 5).status_code == 200
    # Replacing an existing decode right is not counted twice.
    assert put_right(setup, "cam4", 4, **FULL).status_code == 200


def test_cannot_lower_capacity_below_current_decodes(setup):
    for n in range(1, 4):
        put_right(setup, f"cam{n}", n, decode=True)

    lowered = {"label": "Pi", "max_decoders": 2, "outputs": 2}
    assert setup.put("/api/nodes/panelTest", json=lowered).status_code == 409
    lowered["max_decoders"] = 3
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
