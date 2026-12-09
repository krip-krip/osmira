"""Declarative drivers written in the Core (ADR 0018): API, config, web pages."""

import copy
import json
from pathlib import Path

import pytest
from conftest import add_node_instance, instance_config
from test_catalog import PANASONIC as REPORTED_PANASONIC
from test_catalog import catalog, post_status

REPO = Path(__file__).parents[2]
CORE_FORMAT = REPO / "core" / "src" / "osmiracore" / "driver_format.py"
AGENT_FORMAT = (
    REPO / "modules" / "osmiracam" / "src" / "osmiracam" / "control" / "drivers"
    / "definition.py"
)  # fmt: skip
EXAMPLE = REPO / "docs" / "drivers" / "examples" / "panasonic_aw_http.json"
DEFINITION = json.loads(EXAMPLE.read_text())
NAME = DEFINITION["name"]


def create(client, definition: dict | None = None):
    return client.post("/api/drivers", json=definition or DEFINITION)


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


def drive_right(client) -> None:
    full = {"position": 1, "decode": True, "view": True, "control": True}
    assert client.put("/api/instances/panelTest/rights/cam1", json=full).status_code == 200


# --- the same rules as the instances ---------------------------------------------------


def test_core_and_agent_check_definitions_with_the_same_code():
    """driver_format.py is a copy of the agent's definition.py: keep them equal."""
    assert CORE_FORMAT.read_text() == AGENT_FORMAT.read_text()


def test_shipped_example_is_the_documented_one():
    shipped = REPO / "core" / "src" / "osmiracore" / "driver_examples" / EXAMPLE.name
    assert json.loads(shipped.read_text()) == DEFINITION


# --- API ------------------------------------------------------------------------------


def test_create_then_read(client):
    created = create(client)

    assert created.status_code == 201, created.text
    driver = client.get(f"/api/drivers/{NAME}").json()
    assert driver["label"] == DEFINITION["label"]
    assert driver["definition"] == DEFINITION
    assert driver["capabilities"] == {
        "pan_tilt": True, "zoom": True, "focus": True, "autofocus": True, "presets": 100,
    }  # fmt: skip
    assert [d["name"] for d in client.get("/api/drivers").json()] == [NAME]


def test_invalid_definition_is_explained(client):
    bad = copy.deepcopy(DEFINITION)
    bad["commands"]["zoom"]["query"]["cmd"] = "#Z{speed:sped}"

    response = create(client, bad)

    assert response.status_code == 422
    assert response.json()["detail"] == ("commands.zoom.query.cmd: unknown value encoding 'sped'")


@pytest.mark.parametrize("name", ["none", NAME])
def test_taken_names_are_refused(client, name):
    create(client)

    assert create(client, {**DEFINITION, "name": name}).status_code == 409


def test_name_of_a_builtin_driver_is_refused(instance):
    post_status(instance, "panelTest", catalog(REPORTED_PANASONIC))

    response = create(instance, {**DEFINITION, "name": "panasonic_aw"})

    assert response.status_code == 409
    assert "built into a module (nodes “Cadreur 1” (panelTest))" in response.json()["detail"]


def test_update_keeps_the_name(client):
    create(client)

    renamed = client.put(f"/api/drivers/{NAME}", json={**DEFINITION, "name": "other"})
    relabelled = client.put(f"/api/drivers/{NAME}", json={**DEFINITION, "label": "UE150"})

    assert renamed.status_code == 422
    assert relabelled.status_code == 200 and relabelled.json()["label"] == "UE150"


def test_used_driver_cannot_be_deleted(client):
    create(client)
    source_with(client, NAME)

    refused = client.delete(f"/api/drivers/{NAME}")
    client.delete("/api/sources/cam1")
    deleted = client.delete(f"/api/drivers/{NAME}")

    assert refused.status_code == 409 and "used by “CAM 1” (cam1)" in refused.json()["detail"]
    assert deleted.status_code == 204
    assert client.get(f"/api/drivers/{NAME}").status_code == 404


def test_examples_are_offered(client):
    assert client.get("/api/drivers/examples").json() == {EXAMPLE.stem: DEFINITION}


# --- sent to the instances -------------------------------------------------------------


def test_config_carries_the_definition(instance):
    create(instance)
    assert source_with(instance, NAME).status_code == 201
    drive_right(instance)

    control = instance_config(instance.get("/api/nodes/panelTest/config").json())["sources"][0][
        "control"
    ]

    assert control["driver"] == NAME
    assert control["definition"] == DEFINITION


def test_editing_a_used_driver_changes_the_config_version(instance):
    create(instance)
    source_with(instance, NAME)
    drive_right(instance)
    before = instance.get("/api/nodes/panelTest/config").json()["version"]

    instance.put(f"/api/drivers/{NAME}", json={**DEFINITION, "label": "UE150"})

    assert instance.get("/api/nodes/panelTest/config").json()["version"] != before


def test_declarative_driver_has_no_options(client):
    create(client)

    response = source_with(client, NAME, {"min_interval_ms": 40})

    assert response.status_code == 422
    assert "unknown to driver" in response.json()["detail"]


def test_instance_without_the_engine_is_flagged(instance):
    create(instance)
    source_with(instance, NAME)
    drive_right(instance)

    post_status(instance, "panelTest", catalog(REPORTED_PANASONIC))  # older agent: no engines
    old = instance.get("/sources").text
    post_status(instance, "panelTest", {**catalog(REPORTED_PANASONIC), "engines": {"http": 1}})
    new = instance.get("/sources").text

    assert "panelTest cannot run declarative drivers" in old
    assert "cannot run declarative drivers" not in new


# --- web pages ------------------------------------------------------------------------


def test_drivers_page_starts_from_the_example(client):
    assert "Start from the Panasonic example" in client.get("/drivers").text

    page = client.get(f"/drivers/new?example={EXAMPLE.stem}").text

    assert "#PTS{pan:speed}{tilt:speed}" in page


def test_create_from_the_page_then_offered_in_the_source_form(client):
    response = client.post(
        "/drivers/new", data={"definition": json.dumps(DEFINITION)}, follow_redirects=False
    )

    assert response.status_code == 303
    assert NAME in client.get("/drivers").text
    form = client.get("/sources/new").text
    assert f'<option value="{NAME}"' in form and "(Core)" in form


def test_bad_json_keeps_the_text_and_says_why(client):
    response = client.post("/drivers/new", data={"definition": '{"name": "x",'})

    assert response.status_code == 422
    assert "not valid JSON" in response.text
    assert "{&#34;name&#34;: &#34;x&#34;," in response.text or '{"name": "x",' in response.text
