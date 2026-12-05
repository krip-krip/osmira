"""H.264 decodes per node (ADR 0020): one by default, counted on the sources
whose codec is known (declared, seen by the media server, reported by an
instance)."""

import pytest
from conftest import node_status

NODE = {"id": "panelTest", "label": "Pi", "max_decoders": 4, "outputs": 2}


def instance(instance_id: str, node_id: str = "panelTest") -> dict:
    return {
        "id": instance_id,
        "label": instance_id,
        "node_id": node_id,
        "module": "osmiracam",
        "outputs": 1,
        "enabled": True,
        "settings": {},
    }


def source(source_id: str, codec: str | None) -> dict:
    media = {"srt_url": f"srt://mediamtx/{source_id}", "codec": codec}
    return {"id": source_id, "label": source_id.upper(), "media": media}


def put_right(client, source_id: str, position: int, decode: bool = True, inst: str = "cam-op1"):
    body = {"position": position, "decode": decode, "view": decode}
    return client.put(f"/api/instances/{inst}/rights/{source_id}", json=body)


@pytest.fixture
def setup(client):
    """Node panelTest, instance cam-op1, sources: h1 h2 (H.264), e1 e2 (HEVC), a1 (auto)."""
    client.post("/api/nodes", json=NODE)
    client.post("/api/instances", json=instance("cam-op1"))
    for sid, codec in (("h1", "h264"), ("h2", "h264"), ("e1", "hevc"), ("e2", "hevc")):
        client.post("/api/sources", json=source(sid, codec))
    client.post("/api/sources", json=source("a1", None))
    return client


def test_default_is_one_h264_decode(setup):
    assert setup.get("/api/nodes/panelTest").json()["max_h264_decoders"] == 1
    assert put_right(setup, "h1", 1).status_code == 200

    refused = put_right(setup, "h2", 2)
    assert refused.status_code == 409
    assert "H.264" in refused.json()["detail"]

    # HEVC sources, a right without decode and replacing h1 are not limited.
    assert put_right(setup, "e1", 3).status_code == 200
    assert put_right(setup, "h2", 2, decode=False).status_code == 200
    assert put_right(setup, "h1", 1).status_code == 200


def test_limit_is_shared_by_the_instances_of_the_node(setup):
    setup.post("/api/instances", json=instance("cam-op2"))
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "h2", 1, inst="cam-op2").status_code == 409


def test_limit_can_be_raised_not_lowered_below_current(setup):
    body = {"label": "Pi", "max_decoders": 4, "max_h264_decoders": 2, "outputs": 2}
    assert setup.put("/api/nodes/panelTest", json=body).json()["max_h264_decoders"] == 2
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "h2", 2).status_code == 200

    body["max_h264_decoders"] = 1
    assert setup.put("/api/nodes/panelTest", json=body).status_code == 409
    put_right(setup, "h2", 2, decode=False)
    assert setup.put("/api/nodes/panelTest", json=body).status_code == 200
    assert setup.get("/api/nodes").json()[0]["max_h264_decoders"] == 1


def test_new_node_takes_its_limit(client):
    client.post("/api/nodes", json={**NODE, "id": "big", "max_h264_decoders": 3})
    assert client.get("/api/nodes/big").json()["max_h264_decoders"] == 3


def test_codec_reported_by_an_instance_counts(setup):
    """a1 has no declared codec: once the player reports H.264 for it, it counts."""
    assert put_right(setup, "a1", 1).status_code == 200  # codec not known yet
    report = {
        "agent_version": "0.1.0",
        "hostname": "panelTest",
        "player": {
            "running": True,
            "sources": [{"source_id": "a1", "state": "streaming", "fps": 50.0, "codec": "h264"}],
        },
    }
    assert setup.post(
        "/api/nodes/panelTest/status", json=node_status("cam-op1", report)
    ).status_code in (200, 204)

    assert put_right(setup, "h1", 2).status_code == 409
    nodes_page = setup.get("/nodes/groups").text
    assert "H.264 1 / 1" in nodes_page


def test_codec_learnt_later_shows_a_warning(setup):
    """A decode right given while the codec was unknown can exceed the limit:
    the Core warns instead of removing it."""
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "a1", 2).status_code == 200
    a1 = source("a1", "h264")
    a1.pop("id")
    assert setup.put("/api/sources/a1", json=a1).status_code == 200

    page = setup.get("/instances/cam-op1/rights").text
    assert "H.264 <strong>2</strong> of 1" in page
    assert "too many" in page
    report = {"agent_version": "0.1.0", "player": {"running": True}}
    setup.post("/api/nodes/panelTest/status", json=node_status("cam-op1", report))
    groups = setup.get("/nodes/groups").text
    assert "H.264 2 / 1" in groups and "os-stat__value--warning" in groups


def test_moving_an_instance_checks_the_target_node(setup):
    setup.post("/api/nodes", json={**NODE, "id": "other"})
    setup.post("/api/instances", json=instance("cam-op2", node_id="other"))
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "h2", 1, inst="cam-op2").status_code == 200

    body = {k: v for k, v in instance("cam-op2").items() if k != "id"}
    moved = setup.put("/api/instances/cam-op2", json=body)
    assert moved.status_code == 409
    assert "H.264" in moved.json()["detail"]
