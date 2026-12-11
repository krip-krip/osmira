"""MediaMTX read through an agent (ADR 0019 step 5b): the agent of the
MediaMTX machine sends the API answers in its node status; the Core parses
them like the answers it reads itself ("direct")."""

import time

import pytest
from conftest import add_mediamtx, instance_config

from osmiracore.models import SrtSample

SRT = "192.168.104.253:8890"


def raw_report(**overrides) -> dict:
    """What osmira_mediamtx.reader sends: MediaMTX v1.21 answers."""
    stats = {"msRTT": 1.5, "mbpsReceiveRate": 15.0, "packetsReceived": 1000}
    report = {
        "reachable": True,
        "error": None,
        "info": {"version": "v1.21.4"},
        "config": {"srt": True, "srtAddress": ":8890"},
        "paths": [
            {
                "name": "cam1",
                "ready": True,
                "source": {"type": "srtSource"},
                "tracks2": [{"codec": "H265", "codecProps": {"width": 1920, "height": 1080}}],
                "readers": [{"type": "srtConn"}],
            },
            {"name": "cam2", "ready": False, "source": None},
        ],
        "static_sources": {"cam1": {"created": "t0", "typeSpecific": stats}},
        "srtconns": [
            {
                "id": "r1",
                "state": "read",
                "path": "cam1",
                "query": "instance=cam-op1",
                "remoteAddr": "192.168.104.252:5000",
                "msRTT": 2.0,
                "packetsSent": 900,
            }
        ],
    }
    return {**report, **overrides}


def node_status(raw: dict | None, state: str = "running", instance_id: str = "mtx") -> dict:
    report = {"id": instance_id, "module": "mediamtx", "state": state, "status": {}}
    if raw is not None:
        report["status"]["mediamtx"] = raw
    return {
        "agent_version": "0.1.0",
        "addresses": ["127.0.0.1", "192.168.104.253", "fe80::1", "100.64.0.7"],
        "instances": [report],
    }


@pytest.fixture
def agent_mtx(client):
    client.post("/api/nodes", json={"id": "mtx-pc", "label": "PC MediaMTX", "max_decoders": 0})
    response = add_agent_mtx(client)
    assert response.status_code == 201, response.text
    client.post(
        "/api/sources",
        json={
            "id": "cam1",
            "label": "CAM1",
            "media": {"path": "media_server", "media_instance_id": "mtx", "stream_id": "cam1"},
        },
    )
    return client


def add_agent_mtx(client, **settings):
    return client.post(
        "/api/instances",
        json={
            "id": "mtx",
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "settings": {"srt_address": SRT, **settings},
        },
    )


def state(client) -> dict:
    return client.get("/api/instances/mtx/mediamtx").json()


def samples(client) -> list[SrtSample]:
    with client.app.state.session_factory() as session:
        return list(session.query(SrtSample).order_by(SrtSample.link, SrtSample.path))


# --- the instance -----------------------------------------------------------------


def test_through_an_agent_the_api_defaults_to_the_local_machine(agent_mtx):
    mtx = agent_mtx.get("/api/instances/mtx").json()

    assert mtx["node_id"] == "mtx-pc"
    assert mtx["settings"]["api_url"] == "http://127.0.0.1:9997"
    assert mtx["settings"]["srt_address"] == SRT


def test_through_an_agent_the_srt_address_is_required(client):
    client.post("/api/nodes", json={"id": "mtx-pc", "label": "PC", "max_decoders": 0})

    response = client.post(
        "/api/instances",
        json={"id": "mtx", "label": "M", "module": "mediamtx", "node_id": "mtx-pc"},
    )

    assert response.status_code == 422
    assert "srt_address" in response.text


def test_the_node_receives_where_to_read_with_the_credentials(agent_mtx):
    agent_mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "settings": {"srt_address": SRT, "api_username": "osmira", "api_password": "secret"},
        },
    )

    node = agent_mtx.get("/api/nodes/mtx-pc/config").json()
    config = instance_config(node, "mtx")

    assert node["instances"][0]["module"] == "mediamtx"
    assert config["api_url"] == "http://127.0.0.1:9997"
    assert config["api_username"] == "osmira" and config["api_password"] == "secret"
    assert config["version"].startswith("sha256:")


def test_switching_between_direct_and_agent(agent_mtx):
    direct = agent_mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "settings": {"api_url": "http://192.168.104.253:9997", "srt_address": SRT},
        },
    )
    back = agent_mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "settings": {"srt_address": SRT},
        },
    )

    assert direct.json()["node_id"] is None and state(agent_mtx)["read_by"] == "agent"
    assert back.json()["settings"]["api_url"] == "http://127.0.0.1:9997"
    assert agent_mtx.get("/api/nodes/mtx-pc/config").json()["instances"][0]["id"] == "mtx"


# --- reports ------------------------------------------------------------------------


def test_a_report_becomes_samples_and_state(agent_mtx):
    response = agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    st = state(agent_mtx)
    rows = samples(agent_mtx)
    assert response.status_code == 204
    assert st["read_by"] == "agent" and st["node_id"] == "mtx-pc"
    assert st["reachable"] is True and st["version"] == "v1.21.4" and st["paths"] == 2
    assert st["seconds_since"] is not None and st["seconds_since"] < 5
    assert [(r.link, r.path, r.source_id, r.instance_id) for r in rows] == [
        ("instance", "cam1", "cam1", "cam-op1"),
        ("source", "cam1", "cam1", None),
    ]
    assert {r.media_instance_id for r in rows} == {"mtx"}


def test_the_raw_answers_are_not_kept_in_the_node_status(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    kept = agent_mtx.get("/api/nodes/mtx-pc/status").json()["status"]["instances"][0]

    assert kept["status"]["mediamtx"] == {
        "reachable": True,
        "error": None,
        "version": "v1.21.4",
        "paths": 2,
    }


def test_mediamtx_unreachable_from_the_agent(agent_mtx):
    raw = {"reachable": False, "error": "ConnectError: connection refused"}
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw))

    st = state(agent_mtx)

    assert st["reachable"] is False and "connection refused" in st["last_error"]
    assert samples(agent_mtx) == []


def test_the_source_page_shows_the_stream_seen_by_the_agent(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    stream = agent_mtx.get("/api/sources/cam1").json()["server_stream"]

    assert stream["media_instance_id"] == "mtx"
    assert stream["codec"] == "hevc" and stream["width"] == 1920


def test_a_disabled_server_ignores_reports(agent_mtx):
    agent_mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "enabled": False,
            "settings": {"srt_address": SRT},
        },
    )

    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    assert samples(agent_mtx) == []


def test_the_direct_collector_leaves_agent_servers_alone(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))
    collector = agent_mtx.app.state.srt_collector

    agent_mtx.portal.call(collector.collect_once)

    assert state(agent_mtx)["reachable"] is True  # kept, and nothing polled


# --- what the user is told ------------------------------------------------------------


def test_node_never_seen(agent_mtx):
    st = state(agent_mtx)

    assert st["reachable"] is None
    assert "never sent a status" in st["last_error"]


def test_node_offline(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))
    with agent_mtx.app.state.session_factory() as session:
        from osmiracore.models import NodeStatus

        session.get(NodeStatus, "mtx-pc").received_at = time.time() - 120
        session.commit()

    st = state(agent_mtx)

    assert st["reachable"] is False and "offline" in st["last_error"]
    assert st["version"] == "v1.21.4"  # what was seen last stays visible


def test_module_not_installed_on_the_node(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(None, state="missing"))

    assert "not installed on node mtx-pc" in state(agent_mtx)["last_error"]


def test_instance_not_running_yet(agent_mtx):
    status = node_status(None)
    status["instances"] = []
    agent_mtx.post("/api/nodes/mtx-pc/status", json=status)

    st = state(agent_mtx)

    # Normal for a few seconds after a change: waiting, not unreachable.
    assert st["reachable"] is None
    assert "waiting for the agent of node mtx-pc" in st["last_error"]


# --- exposed media and pages ------------------------------------------------------------


def test_exposed_paths_come_from_the_last_report(agent_mtx):
    before = agent_mtx.get("/api/instances/mtx/mediamtx/paths").json()
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    found = agent_mtx.get("/api/instances/mtx/mediamtx/paths").json()

    assert before["reachable"] is False and "no report" in before["error"]
    assert [p["name"] for p in found["paths"]] == ["cam1", "cam2"]
    assert found["paths"][0]["sources"] == ["cam1"]
    assert found["srt_address_detected"] == SRT
    assert found["seconds_since"] is not None


def test_the_nodes_page_says_who_reads_each_server(agent_mtx):
    add_mediamtx(agent_mtx, "direct", "Direct one", "http://10.0.0.2:9997")
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    page = agent_mtx.get("/nodes").text
    node, direct = page.split('aria-label="Direct instances"')

    assert 'aria-label="Node PC MediaMTX"' in node and 'href="/media-servers/mtx"' in node
    assert "Reachable" in node and "Agent" in node
    assert 'href="/media-servers/direct"' in direct and "Not read yet" in direct


def test_create_through_an_agent_from_the_form(client):
    client.post("/api/nodes", json={"id": "mtx-pc", "label": "PC", "max_decoders": 0})
    form = {"id": "mtx", "label": "MediaMTX", "read_by": "agent", "enabled": "on"}

    no_node = client.post("/media-servers/new", data={**form, "srt_address": SRT})
    no_srt = client.post("/media-servers/new", data={**form, "node_id": "mtx-pc"})
    ok = client.post(
        "/media-servers/new",
        data={**form, "node_id": "mtx-pc", "srt_address": SRT, "api_url": "http://ignored:1"},
        follow_redirects=False,
    )

    assert no_node.status_code == 422 and "choose the node" in no_node.text
    assert no_srt.status_code == 422 and "srt_address" in no_srt.text
    assert ok.status_code == 303
    mtx = client.get("/api/instances/mtx").json()
    assert mtx["node_id"] == "mtx-pc"
    assert mtx["settings"]["api_url"] == "http://127.0.0.1:9997"  # the direct URL is ignored


def test_the_form_shows_the_chosen_mode(agent_mtx):
    page = agent_mtx.get("/media-servers/mtx").text

    assert 'name="read_by" value="agent" checked' in page
    assert '<option value="mtx-pc" title="mtx-pc" selected>' in page


def test_detect_through_an_agent_uses_the_node_addresses(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    response = agent_mtx.post(
        "/media-servers/detect", data={"id": "mtx", "read_by": "agent", "node_id": "mtx-pc"}
    )

    assert 'value="192.168.104.253:8890"' in response.text
    assert "100.64.0.7" in response.text  # the other address is offered as a hint


def test_detect_skips_link_local_addresses(agent_mtx):
    status = node_status(raw_report())
    status["addresses"] = [
        "169.254.10.20",
        "192.168.104.253",
    ]  # Windows: an interface without DHCP
    agent_mtx.post("/api/nodes/mtx-pc/status", json=status)

    response = agent_mtx.post(
        "/media-servers/detect", data={"id": "mtx", "read_by": "agent", "node_id": "mtx-pc"}
    )

    assert 'value="192.168.104.253:8890"' in response.text
    assert "169.254" not in response.text


def test_after_switching_to_direct_the_agent_data_is_not_shown_as_direct(agent_mtx):
    agent_mtx.post("/api/nodes/mtx-pc/status", json=node_status(raw_report()))

    agent_mtx.put(
        "/api/instances/mtx",
        json={
            "label": "MediaMTX",
            "module": "mediamtx",
            "settings": {"api_url": "http://192.168.104.253:9997", "srt_address": SRT},
        },
    )
    st = state(agent_mtx)

    assert st["read_by"] == "core" and st["reachable"] is None  # until the Core reads it


def test_the_table_reloads_itself_and_says_waiting(agent_mtx):
    status = node_status(None)
    status["instances"] = []
    agent_mtx.post("/api/nodes/mtx-pc/status", json=status)

    page = agent_mtx.get("/nodes").text
    groups = agent_mtx.get("/nodes/groups").text

    assert 'hx-get="/nodes/groups"' in page
    assert "Waiting" in groups and "Unreachable" not in groups
