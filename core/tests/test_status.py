"""Node status (heartbeat): POST/GET /api/nodes/{id}/status, with what its
instances report, and its display."""

import time

import pytest
from conftest import add_node_instance, node_status

from osmiracore.models import Node
from osmiracore.services import status as heartbeat


def status_body(config_version: str | None = None, **extra) -> dict:
    return {
        "agent_version": "0.1.0",
        "hostname": "panelTest",
        "addresses": ["10.7.1.30", "100.83.219.117"],
        # The node's version (in the node status) and the instance's.
        "node_config_version": config_version,
        "config_version": config_version,
        "selected_source": "cam1",
        "player": {
            "running": True,
            "shown_source": "cam1",
            "sources": [
                {
                    "source_id": "cam1",
                    "state": "streaming",
                    "fps": 49.9,
                    "mbps": 16.2,
                    "width": 1920,
                    "height": 1080,
                    "connects": 1,
                    "decode_errors": 0,
                },
            ],
        },
        "hardware": {
            "model": "Raspberry Pi 4 Model B Rev 1.5",
            "ram_mb": 905,
            "os": "Debian GNU/Linux 13 (trixie)",
        },
        "system": {"temp_c": 51.6, "cma_free_mb": 71},
        **extra,
    }


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    client.post(
        "/api/sources", json={"id": "cam1", "label": "CAM 1", "media": {"srt_url": "srt://m"}}
    )
    client.put(
        "/api/instances/panelTest/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )
    return client


def current_version(client) -> str:
    return client.get("/api/nodes/panelTest/config").json()["version"]


def post_status(client, body: dict):
    """`body`: flat fields of the node and its instance panelTest."""
    return client.post("/api/nodes/panelTest/status", json=node_status("panelTest", body))


def test_never_seen_instance_is_offline(setup):
    st = setup.get("/api/nodes/panelTest/status").json()

    assert st == {
        "node_id": "panelTest",
        "online": False,
        "last_seen": None,
        "seconds_since": None,
        "config_up_to_date": None,
        "status": None,
    }


def test_status_makes_the_instance_online(setup):
    assert post_status(setup, status_body(current_version(setup))).status_code == 204

    st = setup.get("/api/nodes/panelTest/status").json()

    assert st["online"] is True
    assert st["config_up_to_date"] is True
    assert st["status"]["hardware"]["model"].startswith("Raspberry Pi 4")
    [instance] = st["status"]["instances"]
    assert instance["id"] == "panelTest" and instance["state"] == "running"
    assert instance["status"]["player"]["sources"][0]["fps"] == 49.9


def test_config_up_to_date_follows_the_core(setup):
    post_status(setup, status_body(current_version(setup)))

    setup.put("/api/sources/cam1", json={"label": "WIDE", "media": {"srt_url": "srt://m"}})

    assert setup.get("/api/nodes/panelTest/status").json()["config_up_to_date"] is False


def test_unknown_fields_from_a_newer_agent_are_ignored(setup):
    body = status_body(None, gamepad={"connected": True})

    assert post_status(setup, body).status_code == 204


def test_unknown_instance_is_404(client):
    response = client.post("/api/nodes/nope/status", json=status_body())

    assert response.status_code == 404


def test_offline_after_the_timeout(setup):
    post_status(setup, status_body())
    with setup.app.state.session_factory() as session:
        node = session.get(Node, "panelTest")
        soon = heartbeat.node_status(session, node, timeout_s=15, now=time.time() + 10)
        late = heartbeat.node_status(session, node, timeout_s=15, now=time.time() + 20)

    assert soon.online is True
    assert late.online is False
    assert late.seconds_since >= 20


def test_matrix_shows_online_instances(setup):
    before = setup.get("/api/matrix").json()["destinations"][0]["online"]
    post_status(setup, status_body())
    after = setup.get("/api/matrix").json()["destinations"][0]["online"]

    assert (before, after) == (False, True)


def test_nodes_page_shows_status_and_hardware(setup):
    before = setup.get("/nodes").text
    assert "os-node--offline" in before and "never" in before

    post_status(setup, status_body(current_version(setup)))
    groups = setup.get("/nodes/groups").text

    assert "os-dot--success" in groups and "os-node--offline" not in groups
    assert "Raspberry Pi 4 Model B Rev 1.5" in groups
    assert "Config outdated" not in groups
    assert "agent 0.1.0" in groups
    assert 'href="/instances/panelTest"' in groups and "Running" in groups  # its instance
    assert 'hx-trigger="every 5s"' in groups


def test_nodes_page_says_when_the_config_is_outdated(setup):
    post_status(setup, status_body("old"))

    assert "Config outdated" in setup.get("/nodes/groups").text


def test_nodes_page_shows_the_state_reported_by_the_node(setup):
    before = setup.get("/nodes/groups").text
    assert "Offline" in before and 'href="/instances/panelTest"' not in before  # folded

    post_status(setup, status_body())

    groups = setup.get("/nodes/groups").text
    assert "Running" in groups and "<b>Out 1</b> CAM 1" in groups


def two_output_body() -> dict:
    """Instance with 2 outputs: output 1 on a screen showing cam1, output 2
    without a screen keeping cam2 (chosen by the Core)."""
    body = status_body()
    body["player"]["outputs"] = [
        {
            "output": 1,
            "connected": True,
            "screen": "HDMI-A-1 1920x1080@50",
            "selected_source": "cam1",
            "shown_source": "cam1",
        },
        {
            "output": 2,
            "connected": False,
            "screen": None,
            "selected_source": "cam2",
            "shown_source": "cam2",
        },
    ]
    return body


@pytest.fixture
def two_outputs(setup):
    setup.put(
        "/api/instances/panelTest",
        json={"label": "Cadreur 1", "node_id": "panelTest", "outputs": 2},
    )
    setup.post(
        "/api/sources", json={"id": "cam2", "label": "CAM 2", "media": {"srt_url": "srt://m"}}
    )
    setup.put(
        "/api/instances/panelTest/rights/cam2", json={"position": 2, "decode": True, "view": True}
    )
    return setup


def test_output_states_are_kept(two_outputs):
    post_status(two_outputs, two_output_body())

    st = two_outputs.get("/api/nodes/panelTest/status").json()

    outputs = st["status"]["instances"][0]["status"]["player"]["outputs"]
    assert [(o["output"], o["connected"], o["screen"]) for o in outputs] == [
        (1, True, "HDMI-A-1 1920x1080@50"),
        (2, False, None),
    ]


def test_matrix_shows_what_each_output_reports(two_outputs):
    two_outputs.put("/api/instances/panelTest/outputs/1/selection", json={"source_id": "cam2"})
    post_status(two_outputs, two_output_body())  # output 1 still shows cam1

    dest = two_outputs.get("/api/matrix").json()["destinations"]

    assert [(d["connected"], d["screen"], d["shown"]) for d in dest] == [
        (True, "HDMI-A-1 1920x1080@50", "cam1"),
        (False, None, "cam2"),
    ]
    grid = two_outputs.get("/matrix/grid").text
    assert "▣ HDMI-A-1 1920x1080@50" in grid
    assert "no screen" in grid
    assert "showing cam1" in grid  # chosen cam2, the screen still shows cam1


def test_offline_instance_reports_nothing(two_outputs):
    post_status(two_outputs, two_output_body())
    with two_outputs.app.state.session_factory() as session:
        late = heartbeat.output_states(session, timeout_s=15, now=time.time() + 20)

    assert late == {}


def test_older_agent_gives_output_1_only(setup):
    post_status(setup, status_body())  # no player.outputs

    dest = setup.get("/api/matrix").json()["destinations"][0]

    assert (dest["connected"], dest["screen"], dest["shown"]) == (None, None, "cam1")


def test_nodes_page_lists_each_output(two_outputs):
    post_status(two_outputs, two_output_body())

    groups = two_outputs.get("/nodes/groups").text

    assert 'title="HDMI-A-1 1920x1080@50"><b>Out 1</b>' in groups
    assert '<b>Out 2</b> <span class="os-out__problem">No screen</span>' in groups
    assert "cam2 kept" in groups


def test_status_is_deleted_with_its_node(setup):
    post_status(setup, status_body())

    setup.delete("/api/instances/panelTest")
    setup.delete("/api/nodes/panelTest")
    add_node_instance(setup, {"id": "panelTest", "label": "Cadreur 1"})

    assert setup.get("/api/nodes/panelTest/status").json()["online"] is False
