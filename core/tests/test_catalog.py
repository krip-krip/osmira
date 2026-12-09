"""Drivers of the release (ADR 0024) and catalogs reported by the nodes (ADR 0015, 0019)."""

import pytest
from conftest import add_node_instance
from osmira_drivers import CAMERA_DRIVERS

from osmiracore.schemas import DriverInfo
from osmiracore.services import catalog as service
from osmiracore.services.errors import InvalidError

PANASONIC = {
    "name": "panasonic_aw",
    "label": "Panasonic AW (HTTP)",
    "capabilities": {"pan_tilt": True, "zoom": True, "presets": 100},
    "options": [
        {"name": "min_interval_ms", "type": "int", "label": "Gap (ms)", "default": 40},
        {"name": "auth", "type": "choice", "default": "digest", "choices": ["digest", "basic"]},
        {"name": "ratio", "type": "float", "default": 1.0},
        {"name": "tcp", "type": "bool", "default": False},
        {"name": "note", "type": "str", "default": ""},
    ],
}
FAKE = {"name": "fake", "label": "Fake source (tests)", "options": []}


def catalog(*drivers: dict) -> dict:
    return {
        "drivers": list(drivers),
        "inputs": [{"name": "evdev", "label": "USB gamepad"}],
        "gamepads": [{"id": "ds4", "label": "Sony DualShock 4", "usb_ids": ["054c:09cc"]}],
    }


def post_status(client, instance_id: str, cat: dict | None, version: str = "0.1.0") -> None:
    body: dict = {"agent_version": version}
    if cat is not None:
        body["catalog"] = cat
    response = client.post(f"/api/nodes/{instance_id}/status", json=body)
    assert response.status_code == 204, response.text


def source(client, cam_id: str, driver: str = "none", options: dict | None = None):
    return client.post(
        "/api/sources",
        json={
            "id": cam_id,
            "label": cam_id.upper(),
            "media": {"srt_url": "srt://m"},
            "control": {"driver": driver, "host": "10.0.0.1", "options": options or {}},
        },
    )


@pytest.fixture
def two_instances(client):
    for sid in ("p1", "p2"):
        add_node_instance(client, {"id": sid, "label": sid})
    return client


def test_no_catalog_yet(two_instances):
    assert two_instances.get("/api/nodes/p1/catalog").json() is None
    # The drivers of the release are known with no agent connected.
    got = two_instances.get("/api/catalog").json()
    assert [d["name"] for d in got["drivers"]] == list(CAMERA_DRIVERS)
    assert all(d["nodes"] == [] for d in got["drivers"]) and got["nodes"] == []


def test_catalog_is_kept_from_the_status(two_instances):
    post_status(two_instances, "p1", catalog(PANASONIC))

    got = two_instances.get("/api/nodes/p1/catalog").json()
    assert got["agent_version"] == "0.1.0"
    assert got["catalog"]["drivers"][0]["name"] == "panasonic_aw"
    assert got["catalog"]["gamepads"][0]["id"] == "ds4"
    # Not repeated in the status itself.
    status = two_instances.get("/api/nodes/p1/status").json()["status"]
    assert status["catalog"] is None


def test_status_without_catalog_keeps_the_last_one(two_instances):
    post_status(two_instances, "p1", catalog(PANASONIC))
    post_status(two_instances, "p1", None, version="0.0.9")  # older agent

    got = two_instances.get("/api/nodes/p1/catalog").json()
    assert got["agent_version"] == "0.1.0"
    assert [d["name"] for d in got["catalog"]["drivers"]] == ["panasonic_aw"]


def test_newer_agent_fields_are_ignored(two_instances):
    newer = catalog({**PANASONIC, "vendor": "Panasonic"})
    newer["outputs"] = ["midi"]
    post_status(two_instances, "p1", newer)
    assert two_instances.get("/api/nodes/p1/catalog").json()["catalog"]["drivers"]


def test_each_driver_names_the_nodes_that_reported_it(two_instances):
    post_status(two_instances, "p1", catalog(PANASONIC))
    post_status(two_instances, "p2", catalog(PANASONIC, FAKE))

    drivers = {d["name"]: d for d in two_instances.get("/api/catalog").json()["drivers"]}
    assert drivers["fake"]["nodes"] == ["p2"]
    assert drivers["panasonic_aw"]["nodes"] == ["p1", "p2"]
    assert drivers["sony_cgi"]["nodes"] == []


def test_the_release_describes_the_drivers_not_the_nodes(two_instances):
    post_status(two_instances, "p1", catalog({**PANASONIC, "label": "Panasonic AW v2"}))
    drivers = {d["name"]: d for d in two_instances.get("/api/catalog").json()["drivers"]}
    assert drivers["panasonic_aw"]["label"] == CAMERA_DRIVERS["panasonic_aw"].label


def test_unknown_instance(client):
    assert client.get("/api/nodes/nope/catalog").status_code == 404


# --- driver options -----------------------------------------------------------


def test_options_are_checked_with_no_node_connected(two_instances):
    ok = source(two_instances, "cam1", "panasonic_aw", {"min_interval_ms": 60, "auth": "basic"})
    assert ok.status_code == 201, ok.text

    for bad in (
        {"min_interval_ms": "60"},
        {"min_interval_ms": True},
        {"auth": "ntlm"},
        {"colour": "red"},
    ):
        response = source(two_instances, "cam2", "panasonic_aw", bad)
        assert response.status_code == 422, bad


def test_option_types():
    driver = DriverInfo.model_validate(PANASONIC)
    good = {"min_interval_ms": 60, "auth": "basic", "ratio": 2, "tcp": True, "note": "x"}
    assert service.validate_options(driver, good) == good
    for bad in ({"ratio": "fast"}, {"ratio": float("nan")}, {"tcp": 1}, {"note": 3}):
        with pytest.raises(InvalidError):
            service.validate_options(driver, bad)


def test_null_option_means_driver_default(two_instances):
    post_status(two_instances, "p1", catalog(PANASONIC))
    source(two_instances, "cam1", "panasonic_aw", {"min_interval_ms": None, "auth": "basic"})
    options = two_instances.get("/api/sources/cam1").json()["control"]["options"]
    assert options == {"auth": "basic"}


def test_driver_not_in_the_release_is_refused(two_instances):
    response = source(two_instances, "cam1", "panasonic_aw_http")
    assert response.status_code == 422
    assert "not in this release" in response.text


def test_no_driver_has_no_options(two_instances):
    source(two_instances, "cam1", "none", {"min_interval_ms": 40})
    assert two_instances.get("/api/sources/cam1").json()["control"]["options"] == {}


# --- warnings -----------------------------------------------------------------


def test_driver_warnings(two_instances, client):
    source(two_instances, "cam1", "panasonic_aw")
    source(two_instances, "cam2", "none")
    full = {"decode": True, "view": True, "control": True}
    for sid in ("p1", "p2"):
        for pos, cam in enumerate(("cam1", "cam2"), start=1):
            two_instances.put(f"/api/instances/{sid}/rights/{cam}", json={"position": pos, **full})
    post_status(two_instances, "p1", catalog(FAKE))

    with client.app.state.session_factory() as session:
        warnings = service.driver_warnings(session)

    assert warnings == {
        "cam1": [
            "driver panasonic_aw unknown on node p1 (p1)",
            "no catalog from node p2 yet (p2)",
        ]
    }
    # Once p1 knows it and p2 may only watch, nothing to say.
    post_status(two_instances, "p1", catalog(PANASONIC))
    two_instances.put(
        "/api/instances/p2/rights/cam1", json={"position": 1, **full, "control": False}
    )
    with client.app.state.session_factory() as session:
        assert service.driver_warnings(session) == {}
