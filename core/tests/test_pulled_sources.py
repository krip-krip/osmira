"""Pulled sources (ADR 0027): a source with media.pull_url asks its media
server to pull the stream into its path; the Core sends the list to the agent
of the MediaMTX machine, which adds and keeps the paths, and reports them."""

import pytest
from conftest import add_mediamtx, instance_config

SRT = "192.168.104.253:8890"
URL6 = "srt://192.168.105.56:2020?latency=20&passphrase=visible-on-purpose"
URL7 = "rtsp://192.168.105.57/stream"


@pytest.fixture
def mtx(client):
    """A MediaMTX server read through the agent of node mtx-pc."""
    client.post("/api/nodes", json={"id": "mtx-pc", "label": "PC MediaMTX", "max_decoders": 0})
    response = client.post(
        "/api/instances",
        json={
            "id": "mtx",
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "settings": {"srt_address": SRT},
        },
    )
    assert response.status_code == 201, response.text
    return client


def source(source_id: str, path: str, pull_url: str | None = None, server: str = "mtx") -> dict:
    media = {"path": "media_server", "media_instance_id": server, "stream_id": path}
    if pull_url is not None:
        media["pull_url"] = pull_url
    return {"id": source_id, "label": source_id.upper(), "media": media}


def update(source_id: str, path: str, pull_url: str | None = None) -> dict:
    """Body of a PUT: the id is in the route."""
    return {k: v for k, v in source(source_id, path, pull_url).items() if k != "id"}


def mtx_config(client) -> dict:
    return instance_config(client.get("/api/nodes/mtx-pc/config").json(), "mtx")


def report(client, pulled: dict | None, configured: list[str] | None) -> None:
    """A status of the MediaMTX node: the agent's module (0.2+) reports its paths."""
    status = {
        "mediamtx": {
            "reachable": True,
            "error": None,
            "info": {"version": "v1.21.4"},
            "config": {"srt": True, "srtAddress": ":8890"},
            "paths": [{"name": name, "ready": False, "source": None} for name in configured or []],
            "static_sources": {},
            "srtconns": [],
        }
    }
    if pulled is not None:
        status["pulled_paths"] = pulled
        status["configured_paths"] = configured
    response = client.post(
        "/api/nodes/mtx-pc/status",
        json={
            "agent_version": "0.1.0",
            "instances": [
                {"id": "mtx", "module": "mediamtx", "state": "running", "status": status}
            ],
        },
    )
    assert response.status_code in (200, 204), response.text


def exposed(client) -> dict:
    return client.get("/api/instances/mtx/mediamtx/paths").json()


# --- the source ---------------------------------------------------------------------


def test_a_pulled_source_keeps_its_url_readable(mtx):
    created = mtx.post("/api/sources", json=source("cam6", "cam6", URL6))

    assert created.status_code == 201, created.text
    media = mtx.get("/api/sources/cam6").json()["media"]
    assert media["pull_url"] == URL6  # SRT passphrases are not secrets here
    assert media["srt_url"] == f"srt://{SRT}?mode=caller&streamid=read:cam6"


@pytest.mark.parametrize(
    ("media", "message"),
    [
        ({"path": "direct", "host": "h", "port": 1, "pull_url": URL6}, "only for path"),
        (
            {
                "path": "media_server",
                "media_instance_id": "mtx",
                "srt_url": "srt://192.168.104.253:8890?streamid=read:x",
                "pull_url": URL6,
            },
            "the path to pull into",
        ),
        (
            {
                "path": "media_server",
                "media_instance_id": "mtx",
                "stream_id": "cam6",
                "pull_url": "file:///etc/passwd",
            },
            "pull_url",
        ),
    ],
)
def test_invalid_pull_urls_are_refused(mtx, media, message):
    response = mtx.post("/api/sources", json={"label": "X", "media": media})

    assert response.status_code == 422
    assert message in response.text


def test_a_server_read_directly_cannot_pull(client):
    add_mediamtx(client, "direct", "Direct", "http://192.168.104.253:9997")

    response = client.post("/api/sources", json=source("cam6", "cam6", URL6, server="direct"))

    assert response.status_code == 409
    assert "read through the agent" in response.json()["detail"]


def test_a_path_of_the_mediamtx_configuration_cannot_be_pulled(mtx):
    report(mtx, {}, ["cam1", "cam2"])

    refused = mtx.post("/api/sources", json=source("cam1", "cam1", URL6))
    reading_it = mtx.post("/api/sources", json=source("cam2", "cam2"))

    assert refused.status_code == 409 and "MediaMTX configuration" in refused.json()["detail"]
    assert reading_it.status_code == 201  # reading a path of the file stays allowed


def test_one_path_one_url(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    report(mtx, {"cam6": {"state": "ok"}}, ["cam1", "cam6"])

    same = mtx.post("/api/sources", json=source("cam6b", "cam6", URL6))
    other = mtx.post("/api/sources", json=source("cam6c", "cam6", URL7))
    own_change = mtx.put("/api/sources/cam6b", json=update("cam6b", "cam6", URL7))

    assert same.status_code == 201  # one path, read by two sources
    assert other.status_code == 409 and "another URL" in other.json()["detail"]
    assert own_change.status_code == 409  # cam6 still wants URL6


def test_the_owner_may_change_its_url(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    report(mtx, {"cam6": {"state": "ok"}}, ["cam1", "cam6"])

    changed = mtx.put("/api/sources/cam6", json=update("cam6", "cam6", URL7))

    assert changed.status_code == 200, changed.text
    assert mtx_config(mtx)["pulled_paths"] == [{"path": "cam6", "url": URL7}]


# --- the configuration of the MediaMTX node -----------------------------------------


def test_the_agent_receives_the_pulled_paths(mtx):
    before = mtx_config(mtx)
    assert before["pulled_paths"] == []

    mtx.post("/api/sources", json=source("cam7", "cam7", URL7))
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    mtx.post("/api/sources", json=source("cam1", "cam1"))  # from the file: not sent
    after = mtx_config(mtx)

    assert after["pulled_paths"] == [{"path": "cam6", "url": URL6}, {"path": "cam7", "url": URL7}]
    assert after["version"] != before["version"]  # config_changed reaches the agent


def test_removing_the_pull_url_or_the_source_removes_the_path(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    mtx.post("/api/sources", json=source("cam7", "cam7", URL7))

    mtx.put("/api/sources/cam6", json=update("cam6", "cam6"))
    mtx.delete("/api/sources/cam7")

    assert mtx_config(mtx)["pulled_paths"] == []


def test_a_server_with_pulled_sources_stays_read_by_its_agent(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))

    response = mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "settings": {"api_url": "http://192.168.104.253:9997", "srt_address": SRT},
        },
    )

    assert response.status_code == 409 and "cam6" in response.json()["detail"]


# --- what the agent reports ---------------------------------------------------------


def test_origin_and_state_of_each_path(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    mtx.post("/api/sources", json=source("cam7", "cam7", URL7))
    mtx.post("/api/sources", json=source("cam8", "cam8", URL7.replace("57", "58")))
    report(
        mtx,
        {
            "cam6": {"state": "readded", "error": None, "readded": 2, "last_readded": "t1"},
            "cam7": {"state": "conflict", "error": None, "readded": 0, "last_readded": None},
        },
        ["cam1", "cam6", "cam7"],
    )

    found = exposed(mtx)

    origins = {p["name"]: p["origin"] for p in found["paths"]}
    assert origins == {"cam1": "mediamtx", "cam6": "osmira", "cam7": "mediamtx"}
    pulled = {p["path"]: p for p in found["pulled"]}
    assert pulled["cam6"]["state"] == "readded" and pulled["cam6"]["readded"] == 2
    assert pulled["cam6"]["sources"] == ["cam6"] and pulled["cam6"]["url"] == URL6
    assert pulled["cam7"]["state"] == "conflict"
    assert pulled["cam8"]["state"] == "pending"  # not reported yet


def test_an_older_agent_leaves_the_paths_pending(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    report(mtx, None, ["cam1"])  # module 0.1: no pulled_paths in its status

    found = exposed(mtx)

    assert [p["state"] for p in found["pulled"]] == ["pending"]
    assert all(p["origin"] == "mediamtx" for p in found["paths"])


def test_pulled_paths_are_listed_without_any_report(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))

    found = exposed(mtx)

    assert found["reachable"] is False
    assert [(p["path"], p["state"]) for p in found["pulled"]] == [("cam6", "pending")]


# --- web form ------------------------------------------------------------------------


FORM = {
    "label": "CAM 6",
    "path": "media_server",
    "media_instance_id": "mtx",
    "stream_id": "cam6",
    "latency_ms": "20",
    "driver": "none",
    "options": "{}",
}


def test_the_web_form_creates_and_stops_a_pulled_source(mtx):
    created = mtx.post(
        "/sources/new",
        data={**FORM, "id": "cam6", "pulled": "true", "pull_url": URL6},
        follow_redirects=False,
    )
    assert created.status_code == 303, created.text
    assert mtx.get("/api/sources/cam6").json()["media"]["pull_url"] == URL6

    stopped = mtx.post("/sources/cam6", data=FORM, follow_redirects=False)  # box unchecked

    assert stopped.status_code == 303
    assert mtx.get("/api/sources/cam6").json()["media"]["pull_url"] is None
    assert mtx_config(mtx)["pulled_paths"] == []


def test_a_pulled_source_needs_its_url_in_the_form(mtx):
    response = mtx.post("/sources/new", data={**FORM, "pulled": "true", "pull_url": " "})

    assert response.status_code == 422
    assert "Pull URL: required" in response.text
