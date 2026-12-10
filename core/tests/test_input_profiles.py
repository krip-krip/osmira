"""Gamepad profile library, gamepad settings of an instance, and their config blocks."""

import copy
import re

import pytest
from conftest import add_node_instance, instance_config
from osmira_drivers.inputs import DS4

INSTANCE = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 2}
CONFIG_URL = "/api/nodes/panelTest/config"


def profile(profile_id: str = "soft", **data_changes) -> dict:
    data = copy.deepcopy(DS4.default_profile)
    data.update(data_changes)
    return {"id": profile_id, "label": profile_id.title(), "gamepad": "ds4", "data": data}


@pytest.fixture
def setup(client):
    add_node_instance(client, INSTANCE)
    add_node_instance(client, {**INSTANCE, "id": "other", "label": "Other", "outputs": 1})
    return client


def version(client, instance: str = "panelTest") -> str:
    return client.get(f"/api/nodes/{instance}/config").json()["version"]


# --- library ------------------------------------------------------------------------


def test_default_ds4_profile_is_valid(client):
    response = client.post("/api/input-profiles", json=profile("ds4-default"))

    assert response.status_code == 201
    assert response.json()["data"]["axes"]["ABS_X"]["deadzone"] == 0.15
    assert response.json()["data"]["rumble"] == {
        "camera_error": False,
        "preset_store": False,
        "preset_recall": False,
    }


def test_crud(client):
    assert client.post("/api/input-profiles", json=profile()).status_code == 201
    assert client.post("/api/input-profiles", json=profile()).status_code == 409

    changed = profile(rumble={"preset_store": True})
    changed["data"]["axes"]["ABS_X"]["max_speed"] = 0.5  # less sensitive pan
    del changed["id"]
    assert client.put("/api/input-profiles/soft", json=changed).status_code == 200

    got = client.get("/api/input-profiles/soft").json()
    assert got["data"]["rumble"]["preset_store"] is True
    assert got["data"]["rumble"]["camera_error"] is False
    assert got["data"]["axes"]["ABS_X"]["max_speed"] == 0.5
    assert [p["id"] for p in client.get("/api/input-profiles").json()] == ["soft"]

    assert client.delete("/api/input-profiles/soft").status_code == 204
    assert client.get("/api/input-profiles/soft").status_code == 404


def test_id_is_generated_when_absent_and_labels_are_unique(client):
    body = profile()
    del body["id"]

    created = client.post("/api/input-profiles", json=body)

    assert created.status_code == 201
    assert re.fullmatch(r"prf-[2-9a-z]{6}", created.json()["id"])
    again = client.post("/api/input-profiles", json={**body, "label": " SOFT"})
    assert again.status_code == 409 and "already used" in again.text
    other = client.post("/api/input-profiles", json={**body, "label": "Hard"}).json()
    renamed = {k: v for k, v in body.items() if k != "id"}
    assert client.put(f"/api/input-profiles/{other['id']}", json=renamed).status_code == 409
    labels = [p["label"] for p in client.get("/api/input-profiles").json()]
    assert labels == ["Hard", "Soft"]  # sorted by label


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"axes": {"ABS_X": {"action": "roll"}}}, "action"),
        ({"axes": {"ABS_X": {"action": "pan", "deadzone": 0.95}}}, "deadzone"),
        ({"axes": {"BTN_SOUTH": {"action": "pan"}}}, "not an axis"),
        ({"axes": {"ABS_WHEEL": {"action": "pan"}}}, "not an axis"),
        ({"buttons": {"ABS_X": {"action": "stop"}}}, "not a button"),
        ({"buttons": {"BTN_SOUTH": {"action": "preset", "number": 101}}}, "number"),
        ({"buttons": {"BTN_TL": {"action": "select_source", "target": "up"}}}, "target"),
        ({"buttons": {"BTN_START": {"action": "jump"}}}, "action"),
        ({"rumble": "yes"}, "rumble"),
        ({"rumble": {"camera_error": "yes"}}, "camera_error"),
        ({"rumble": {"always": True}}, "always"),
        ({"axes": {"ABS_HAT0X": {"action": "next"}}}, "action"),
    ],
)
def test_invalid_profiles_are_refused(client, change, message):
    body = profile()
    body["data"].update(change)

    response = client.post("/api/input-profiles", json=body)

    assert response.status_code == 422
    assert message in response.text


def test_unknown_gamepad_model_is_refused(client):
    response = client.post("/api/input-profiles", json={**profile(), "gamepad": "xbox"})

    assert response.status_code == 422
    assert "unknown gamepad model" in response.text


def test_gamepad_models(client):
    [ds4] = client.get("/api/input-profiles/gamepads").json()

    assert ds4["id"] == "ds4"
    assert {"id": "left_stick_x", "code": "ABS_X", "label": "Left stick, left/right",
            "kind": "stick"} in ds4["controls"]  # fmt: skip
    assert ds4["default_profile"]["axes"]["ABS_Y"]["invert"] is True


# --- instance settings -----------------------------------------------------------


def test_instance_control_defaults(setup):
    assert setup.get("/api/instances/panelTest/control").json() == {
        "profile_id": None,
        "output": 1,
    }


def test_instance_control(setup):
    setup.post("/api/input-profiles", json=profile())

    response = setup.put(
        "/api/instances/panelTest/control", json={"profile_id": "soft", "output": 2}
    )

    assert response.status_code == 200
    assert setup.get("/api/instances/panelTest/control").json() == {
        "profile_id": "soft",
        "output": 2,
    }
    assert setup.get("/api/input-profiles/soft").json()["instances"] == ["panelTest"]


def test_instance_control_errors(setup):
    url = "/api/instances/panelTest/control"
    assert setup.put(url, json={"profile_id": "missing"}).status_code == 404
    assert setup.put(url, json={"output": 3}).status_code == 409  # 2 outputs
    assert setup.put("/api/instances/nope/control", json={}).status_code == 404


def test_fewer_outputs_follow_the_last_one(setup):
    setup.put("/api/instances/panelTest/control", json={"output": 2})
    setup.put(
        "/api/instances/panelTest",
        json={"label": "Cadreur 1", "node_id": "panelTest", "outputs": 1},
    )

    assert setup.get("/api/instances/panelTest/control").json()["output"] == 1


def test_deleting_a_profile_goes_back_to_the_built_in_one(setup):
    setup.post("/api/input-profiles", json=profile())
    setup.put("/api/instances/panelTest/control", json={"profile_id": "soft", "output": 2})

    setup.delete("/api/input-profiles/soft")

    assert setup.get("/api/instances/panelTest/control").json() == {
        "profile_id": None,
        "output": 2,
    }


# --- config -----------------------------------------------------------------------


def test_profile_and_output_in_the_config(setup):
    setup.post("/api/input-profiles", json=profile(rumble={"preset_store": True}))
    setup.put("/api/instances/panelTest/control", json={"profile_id": "soft", "output": 2})

    block = instance_config(setup.get(CONFIG_URL).json())["input"]

    assert block["output"] == 2
    assert block["profile"]["id"] == "soft"
    assert block["profile"]["rumble"]["preset_store"] is True
    assert block["profile"]["axes"]["ABS_HAT0X"]["action"] == "select_source"
    assert block["profile"]["match"] == {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]}
    assert block["profile"]["buttons"]["BTN_SOUTH"] == {"action": "preset", "number": 1}


def test_version_changes_with_the_profile_used_only(setup):
    setup.post("/api/input-profiles", json=profile("soft"))
    setup.post("/api/input-profiles", json=profile("hard"))
    setup.put("/api/instances/panelTest/control", json={"profile_id": "soft"})
    before, other_before = version(setup), version(setup, "other")

    hard = profile("hard", rumble={"camera_error": True})
    del hard["id"]
    setup.put("/api/input-profiles/hard", json=hard)  # not used by panelTest
    assert version(setup) == before

    soft = profile("soft", rumble={"camera_error": True})
    del soft["id"]
    setup.put("/api/input-profiles/soft", json=soft)
    assert version(setup) != before  # panelTest reloads (config_changed)
    assert version(setup, "other") == other_before
