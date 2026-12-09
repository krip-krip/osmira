import copy
import re

CAM1 = {
    "id": "cam1",
    "label": "CAM 1",
    "media": {
        "srt_url": "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1",
        "latency_ms": 20,
        "codec": "hevc",
    },
    "control": {
        "driver": "panasonic_aw",
        "host": "192.168.105.51",
        "port": 80,
        "username": "admin",
        "password": "secret",
        "options": {},
    },
}


def update_body(source: dict) -> dict:
    """Same source, as a PUT body (no id)."""
    body = copy.deepcopy(source)
    del body["id"]
    return body


def test_create_then_get(client):
    created = client.post("/api/sources", json=CAM1)

    assert created.status_code == 201
    source = client.get("/api/sources/cam1").json()
    assert source["label"] == "CAM 1"
    for key, value in CAM1["media"].items():
        assert source["media"][key] == value
    # Only an SRT URL given: direct, the URL is imposed (override).
    assert source["media"]["path"] == "direct"
    assert source["media"]["srt_url_overridden"] is True
    assert source["control"]["host"] == "192.168.105.51"


def test_password_is_never_returned(client):
    created = client.post("/api/sources", json=CAM1).json()
    listed = client.get("/api/sources").json()

    for source in (created, listed[0]):
        assert "password" not in source["control"]
        assert source["control"]["password_set"] is True


def test_minimal_source_uses_defaults(client):
    body = {"id": "cam2", "label": "CAM 2", "media": {"srt_url": "srt://mediamtx:8890"}}

    source = client.post("/api/sources", json=body).json()

    # Codec not declared: auto (the instances play what they receive).
    assert source["media"]["codec"] is None
    assert source["media"]["latency_ms"] == 20
    assert source["media"]["type"] == "srt"
    assert source["media"]["path"] == "direct"  # straight from the sender
    assert source["control"]["driver"] == "none"  # not a camera
    assert source["control"]["password_set"] is False


def test_only_srt_streams_for_now(client):
    body = {"id": "cam2", "label": "CAM 2", "media": {"type": "rtmp", "srt_url": "srt://x:1"}}

    assert client.post("/api/sources", json=body).status_code == 422


def test_list_is_sorted_by_label(client):
    for source_id, label in (("a", "cam 3"), ("b", "CAM 1"), ("c", "Cam 2")):
        client.post("/api/sources", json={**CAM1, "id": source_id, "label": label})

    labels = [c["label"] for c in client.get("/api/sources").json()]

    assert labels == ["CAM 1", "Cam 2", "cam 3"]


def test_id_is_generated_when_absent(client):
    body = {key: value for key, value in CAM1.items() if key != "id"}

    response = client.post("/api/sources", json=body)

    assert response.status_code == 201
    assert re.fullmatch(r"src-[23456789abcdefghjkmnpqrstuvwxyz]{6}", response.json()["id"])


def test_duplicate_label_is_a_conflict(client):
    client.post("/api/sources", json=CAM1)

    response = client.post("/api/sources", json={**CAM1, "id": "cam2", "label": " cam 1 "})

    assert response.status_code == 409
    assert "already used" in response.json()["detail"]


def test_label_change_keeps_the_id_and_refuses_a_taken_label(client):
    client.post("/api/sources", json=CAM1)
    client.post("/api/sources", json={**CAM1, "id": "cam2", "label": "CAM 2"})
    body = {key: value for key, value in CAM1.items() if key != "id"}

    renamed = client.put("/api/sources/cam1", json={**body, "label": "Plateau gauche"})
    taken = client.put("/api/sources/cam1", json={**body, "label": "cam 2"})

    assert renamed.status_code == 200
    assert renamed.json()["id"] == "cam1"
    assert taken.status_code == 409


def test_duplicate_id_is_a_conflict(client):
    client.post("/api/sources", json=CAM1)

    response = client.post("/api/sources", json=CAM1)

    assert response.status_code == 409


def test_invalid_data_is_rejected(client):
    bad_id = {**CAM1, "id": "cam 1"}
    bad_url = {**CAM1, "media": {**CAM1["media"], "srt_url": "rtsp://cam"}}
    unknown_field = {**CAM1, "colour": "red"}

    for body in (bad_id, bad_url, unknown_field):
        assert client.post("/api/sources", json=body).status_code == 422


def test_update_replaces_fields(client):
    client.post("/api/sources", json=CAM1)
    body = update_body(CAM1)
    body["label"] = "WIDE"
    body["media"]["latency_ms"] = 80

    updated = client.put("/api/sources/cam1", json=body).json()

    assert updated["label"] == "WIDE"
    assert updated["media"]["latency_ms"] == 80


def test_update_without_password_keeps_it(client):
    client.post("/api/sources", json=CAM1)
    body = update_body(CAM1)
    del body["control"]["password"]

    updated = client.put("/api/sources/cam1", json=body).json()

    assert updated["control"]["password_set"] is True


def test_update_with_empty_password_clears_it(client):
    client.post("/api/sources", json=CAM1)
    body = update_body(CAM1)
    body["control"]["password"] = ""

    updated = client.put("/api/sources/cam1", json=body).json()

    assert updated["control"]["password_set"] is False


def test_delete(client):
    client.post("/api/sources", json=CAM1)

    assert client.delete("/api/sources/cam1").status_code == 204
    assert client.get("/api/sources/cam1").status_code == 404


def test_unknown_source_is_404(client):
    assert client.get("/api/sources/nope").status_code == 404
    assert client.put("/api/sources/nope", json=update_body(CAM1)).status_code == 404
    assert client.delete("/api/sources/nope").status_code == 404


def test_data_survives_restart(tmp_path):
    from fastapi.testclient import TestClient

    from osmiracore.main import create_app
    from osmiracore.settings import Settings

    settings = Settings(db_path=tmp_path / "core.db")
    with TestClient(create_app(settings)) as first:
        first.post("/api/sources", json=CAM1)
    with TestClient(create_app(settings)) as second:
        assert second.get("/api/sources/cam1").status_code == 200
