"""Pages name sources, instances and nodes by their label; the id is only on
hover (`title`), never the visible text (ADR 0023)."""

import re

from conftest import add_mediamtx, add_node_instance
from test_catalog import PANASONIC, catalog, post_status
from test_drivers import NAME as DRIVER
from test_drivers import create as create_driver
from test_input_profiles import profile


def visible(page: str) -> str:
    """The text a person reads: tags and their attributes removed."""
    return re.sub(r"<[^>]*>", " ", page)


def media_server(client) -> str:
    """A media server with a generated id; returns that id."""
    return add_mediamtx(client, None, "MediaMTX régie", "http://127.0.0.1:9997").json()["id"]


def source(client, server_id: str, **control: object) -> str:
    body = {
        "label": "CAM 1",
        "media": {"path": "media_server", "media_instance_id": server_id, "stream_id": "cam1"},
        "control": control or {"driver": "none"},
    }
    response = client.post("/api/sources", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_sources_page_names_the_media_server_by_its_label(client):
    server_id = media_server(client)
    source(client, server_id)

    page = client.get("/sources").text

    assert f'title="{server_id}">MediaMTX régie</a> / cam1' in page
    assert server_id not in visible(page)


def test_sources_page_shows_the_driver_label(client):
    create_driver(client)
    source(client, media_server(client), driver=DRIVER, host="10.0.0.1")

    page = client.get("/sources").text

    assert f'<span title="{DRIVER}">Panasonic AW (HTTP, declarative)</span>' in page


def test_drivers_page_names_the_sources_that_use_a_driver(client):
    create_driver(client)
    source_id = source(client, media_server(client), driver=DRIVER, host="10.0.0.1")

    page = client.get("/drivers").text

    assert f'title="{source_id}">CAM 1</a>' in page
    assert source_id not in visible(page)


def test_profiles_page_names_the_instances_by_their_label(client):
    add_node_instance(client, {"id": "ins-abc123", "label": "Cadreur 1"})
    client.post("/api/input-profiles", json=profile())
    client.put("/api/instances/ins-abc123/control", json={"profile_id": "soft", "output": 1})

    page = client.get("/profiles").text

    assert 'title="ins-abc123">Cadreur 1</a>' in page
    assert "ins-abc123" not in visible(page)


def test_media_server_pages_use_the_label_and_never_ask_an_id(client):
    server_id = media_server(client)

    new = client.get("/media-servers/new").text
    edit = client.get(f"/media-servers/{server_id}").text

    assert 'name="id"' not in new
    assert "<h1>MediaMTX régie</h1>" in edit


def test_node_metrics_page_uses_the_node_label(client):
    add_node_instance(client, {"id": "node-abc123", "label": "Pi régie"})

    page = client.get("/nodes/node-abc123/metrics").text

    assert '<h1 title="node-abc123">Pi régie: system</h1>' in page
    assert "node-abc123" not in visible(page)


def test_driver_known_by_names_the_nodes_by_their_label(client):
    add_node_instance(client, {"id": "node-abc123", "label": "Pi régie"})
    post_status(client, "node-abc123", catalog(PANASONIC))

    page = client.post("/sources/driver-options", data={"driver": "panasonic_aw"}).text

    assert '<span title="node-abc123">Pi régie</span>' in page
    assert "node-abc123" not in visible(page)
