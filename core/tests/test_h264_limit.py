"""H.264 decodes per node (ADR 0020): one by default. Since ADR 0022 the
instance applies it in its decoding window: the Core no longer refuses a
right, it shows what the node reports decoding."""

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


def test_h264_rights_are_not_refused_by_the_core(setup):
    """ADR 0022: the window of the instance keeps one H.264 decode at most."""
    setup.post("/api/instances", json=instance("cam-op2"))
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "h2", 2).status_code == 200
    assert put_right(setup, "h2", 1, inst="cam-op2").status_code == 200


def test_limit_can_be_changed(setup):
    put_right(setup, "h1", 1)
    put_right(setup, "h2", 2)
    body = {"label": "Pi", "max_decoders": 4, "max_h264_decoders": 2, "outputs": 2}
    assert setup.put("/api/nodes/panelTest", json=body).json()["max_h264_decoders"] == 2
    body["max_h264_decoders"] = 1
    assert setup.put("/api/nodes/panelTest", json=body).status_code == 200


def test_new_node_takes_its_limit(client):
    client.post("/api/nodes", json={**NODE, "id": "big", "label": "Big", "max_h264_decoders": 3})
    assert client.get("/api/nodes/big").json()["max_h264_decoders"] == 3


def report_decoding(client, *sources: tuple[str, str]) -> None:
    report = {
        "agent_version": "0.1.0",
        "hostname": "panelTest",
        "player": {
            "running": True,
            "sources": [
                {"source_id": sid, "state": "streaming", "fps": 50.0, "codec": codec}
                for sid, codec in sources
            ],
        },
    }
    response = client.post("/api/nodes/panelTest/status", json=node_status("cam-op1", report))
    assert response.status_code in (200, 204)


def test_nodes_page_shows_what_the_node_decodes(setup):
    report_decoding(setup, ("a1", "h264"), ("e1", "hevc"), ("e2", "hevc"))

    groups = setup.get("/nodes/groups").text

    assert "3 / 4 · H.264 1 / 1" in groups
    assert "os-stat__value--warning" not in groups


def test_too_many_h264_decodes_are_shown_as_a_warning(setup):
    report_decoding(setup, ("h1", "h264"), ("h2", "h264"))

    groups = setup.get("/nodes/groups").text

    assert "H.264 2 / 1" in groups and "os-stat__value--warning" in groups


def test_moving_an_instance_is_not_limited_by_decoders(setup):
    setup.post("/api/nodes", json={**NODE, "id": "other", "label": "Other"})
    setup.post("/api/instances", json=instance("cam-op2", node_id="other"))
    assert put_right(setup, "h1", 1).status_code == 200
    assert put_right(setup, "h2", 1, inst="cam-op2").status_code == 200

    body = {k: v for k, v in instance("cam-op2").items() if k != "id"}
    assert setup.put("/api/instances/cam-op2", json=body).status_code == 200
