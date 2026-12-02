"""Source format: auto by default, received format from the instances, warnings."""

import sqlite3

import pytest
from conftest import add_node_instance, node_status
from fastapi.testclient import TestClient

from osmiracore.db import OutdatedSchema
from osmiracore.main import create_app
from osmiracore.settings import Settings


def player_source(fps: float, width: int = 1920, height: int = 1080) -> dict:
    return {"source_id": "cam1", "state": "streaming", "fps": fps, "width": width, "height": height}


def report(client, *cams: dict) -> None:
    body = {"agent_version": "0.1.0", "player": {"running": True, "sources": list(cams)}}
    sent = node_status("panelTest", body)
    assert client.post("/api/nodes/panelTest/status", json=sent).status_code == 204


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    client.post(
        "/api/sources", json={"id": "cam1", "label": "CAM 1", "media": {"srt_url": "srt://m"}}
    )
    return client


def declare(client, **media) -> None:
    body = {"label": "CAM 1", "media": {"srt_url": "srt://m", **media}}
    assert client.put("/api/sources/cam1", json=body).status_code == 200


def test_nothing_received_yet(setup):
    source = setup.get("/api/sources/cam1").json()

    assert source["received"] is None
    assert source["warnings"] == []


def test_received_format_comes_from_the_instances(setup):
    report(setup, player_source(49.9))

    source = setup.get("/api/sources/cam1").json()

    assert source["received"]["instance_id"] == "panelTest"
    assert (source["received"]["width"], source["received"]["height"]) == (1920, 1080)
    assert source["received"]["fps"] == 49.9
    assert source["warnings"] == []  # auto: nothing to compare


def test_a_source_without_picture_is_not_received(setup):
    report(setup, player_source(0))

    assert setup.get("/api/sources/cam1").json()["received"] is None


def test_declared_values_matching_the_stream(setup):
    declare(setup, width=1920, height=1080, fps=50, codec="hevc")
    report(setup, player_source(49.2))

    assert setup.get("/api/sources/cam1").json()["warnings"] == []


def test_declared_values_differing_from_the_stream(setup):
    declare(setup, width=1920, height=1080, fps=50)
    report(setup, player_source(25.0, 1280, 720))

    warnings = setup.get("/api/sources/cam1").json()["warnings"]

    assert warnings == [
        "declared 1920x1080, received 1280x720",
        "declared 50 fps, received 25.0 fps",
    ]


def test_form_blank_fields_mean_auto(setup):
    form = {
        "label": "CAM 1",
        "via": "direct",
        "srt_url": "srt://m",
        "latency_ms": "40",
        "codec": "",
        "width": "",
        "height": "",
        "fps": "",
        "driver": "none",
        "options": "{}",
    }

    setup.post("/sources/cam1", data=form)

    full = setup.get("/api/sources/cam1").json()["media"]
    media = {k: full[k] for k in ("srt_url", "latency_ms", "codec", "width", "height", "fps")}
    assert media == {
        "srt_url": "srt://m",
        "latency_ms": 40,
        "codec": None,
        "width": None,
        "height": None,
        "fps": None,
    }


def test_sources_page_shows_auto_received_and_warnings(setup):
    page = setup.get("/sources").text
    assert ">Auto<" in page

    declare(setup, fps=25)
    report(setup, player_source(50.0))
    page = setup.get("/sources").text

    assert "1920x1080 · 50.0 fps" in page
    assert "via panelTest" in page
    assert 'os-badge--warning">declared 25 fps, received 50.0 fps<' in page


def test_outdated_database_is_refused_with_a_clear_message(tmp_path):
    # A database created before the format became optional (NOT NULL columns).
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE sources (id VARCHAR(32) PRIMARY KEY, label VARCHAR NOT NULL,"
            " media_srt_url VARCHAR NOT NULL, media_latency_ms INTEGER NOT NULL,"
            " media_codec VARCHAR NOT NULL, media_width INTEGER NOT NULL,"
            " media_height INTEGER NOT NULL, media_fps INTEGER NOT NULL,"
            " control_driver VARCHAR NOT NULL, control_host VARCHAR, control_port INTEGER,"
            " control_username VARCHAR, control_password VARCHAR, control_options JSON NOT NULL)"
        )

    with pytest.raises(OutdatedSchema, match="delete this file"):
        with TestClient(create_app(Settings(db_path=db))):
            pass
