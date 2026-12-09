"""Camera drivers of the release (ADR 0024): read-only API, page, node config."""

import pytest
from conftest import add_node_instance, instance_config
from osmira_drivers import CAMERA_DRIVERS
from test_catalog import PANASONIC as REPORTED_PANASONIC
from test_catalog import catalog, post_status


def source_with(client, driver: str, options: dict | None = None):
    return client.post(
        "/api/sources",
        json={
            "id": "cam1",
            "label": "CAM 1",
            "media": {"srt_url": "srt://m"},
            "control": {"driver": driver, "host": "192.168.105.51", "options": options or {}},
        },
    )


@pytest.fixture
def instance(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    return client


def test_api_lists_the_release_with_its_users(instance):
    assert source_with(instance, "sony_cgi").status_code == 201
    post_status(instance, "panelTest", catalog(REPORTED_PANASONIC))

    got = {d["name"]: d for d in instance.get("/api/drivers").json()}
    assert list(got) == list(CAMERA_DRIVERS)
    assert got["sony_cgi"]["sources"] == ["cam1"]
    assert got["sony_cgi"]["options"][3]["name"] == "pan_tilt_max_speed"
    assert got["panasonic_aw"]["nodes"] == ["panelTest"] and got["panasonic_aw"]["sources"] == []
    assert got["sony_cgi"]["tested_with"] == ["Sony ILME-FR7 (firmware 4.00)"]
    assert got["fake"]["test_only"] and not got["sony_cgi"]["test_only"]


def test_api_one_driver(client):
    assert client.get("/api/drivers/canon_wvhttp").json()["label"] == "Canon CR-N (WebView HTTP)"
    assert client.get("/api/drivers/panasonic_aw_http").status_code == 404


def test_api_is_read_only(client):
    assert client.post("/api/drivers", json={"name": "x"}).status_code == 405
    assert client.delete("/api/drivers/panasonic_aw").status_code == 405


def test_config_carries_the_driver_name_only(instance):
    assert source_with(instance, "panasonic_aw", {"auth": "basic"}).status_code == 201
    full = {"position": 1, "decode": True, "view": True, "control": True}
    assert instance.put("/api/instances/panelTest/rights/cam1", json=full).status_code == 200

    node_config = instance.get("/api/nodes/panelTest/config").json()
    control = instance_config(node_config)["sources"][0]["control"]
    assert control["driver"] == "panasonic_aw"
    assert control["options"] == {"auth": "basic"}
    assert "definition" not in control


def test_drivers_page_lists_the_release(client):
    page = client.get("/drivers").text
    for driver in CAMERA_DRIVERS.values():
        assert driver.label in page
    assert "/drivers/new" not in page


def test_source_form_offers_the_release_with_no_node(client):
    page = client.get("/sources/new").text
    for driver in CAMERA_DRIVERS.values():
        assert f'value="{driver.name}"' in page
