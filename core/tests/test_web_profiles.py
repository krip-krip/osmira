"""Profile pages: list, editor on the gamepad drawing, instance gamepad settings."""

import copy

from conftest import add_node_instance
from osmira_drivers.inputs import DS4

from osmiracore.schemas import ProfileData
from osmiracore.web.profiles import to_data, to_values

INSTANCE = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 2}


def form_of(profile_id: str, label: str, data: dict) -> dict[str, str]:
    """What the browser sends for a profile shown in the editor."""
    values = to_values(profile_id, label, data)
    return {k: v for k, v in values.items() if v != ""}  # unchecked boxes are not sent


def test_form_round_trip_keeps_the_profile():
    default = copy.deepcopy(DS4.default_profile)

    back = to_data(DS4, form_of("p", "P", default))

    assert ProfileData.model_validate(back) == ProfileData.model_validate(default)


def test_empty_list(client):
    page = client.get("/profiles")

    assert page.status_code == 200
    assert "No profile yet" in page.text
    assert 'href="/profiles/new?gamepad=ds4"' in page.text


def test_new_profile_page_shows_the_drawing_and_the_default_profile(client):
    page = client.get("/profiles/new")

    assert page.status_code == 200
    assert 'data-code="ABS_X"' in page.text  # drawing
    assert '<tr data-code="BTN_SOUTH">' in page.text  # one row per control
    assert '<option value="pan" selected>' in page.text
    assert 'name="ABS_RY.max_speed" value="1.0"' in page.text  # zoom sensitivity
    assert 'name="rumble.camera_error"' in page.text
    assert 'name="rumble.preset_store"' in page.text
    assert 'name="rumble.preset_recall"' in page.text
    assert '<option value="select_source" selected>' in page.text  # D-pad left/right
    assert "placeholder" not in page.text  # help goes behind the "?"
    assert "os-padmap__drawing" in page.text


def test_create_from_the_form(client):
    data = copy.deepcopy(DS4.default_profile)
    data["axes"]["ABS_X"]["max_speed"] = 0.5
    data["rumble"] = {"camera_error": True, "preset_store": False, "preset_recall": True}
    data["axes"]["ABS_HAT0Y"] = {"action": "select_source", "invert": True}
    form = form_of("ds4-soft", "DS4 soft", data)
    form["gamepad"] = "ds4"

    response = client.post("/profiles/new", data=form, follow_redirects=False)

    assert response.status_code == 303
    saved = client.get("/api/input-profiles/ds4-soft").json()
    assert saved["data"]["axes"]["ABS_X"]["max_speed"] == 0.5
    assert saved["data"]["rumble"] == {
        "camera_error": True,
        "preset_store": False,
        "preset_recall": True,
    }
    assert saved["data"]["axes"]["ABS_HAT0Y"]["action"] == "select_source"
    assert saved["data"]["axes"]["ABS_HAT0Y"]["invert"] is True
    assert saved["data"]["axes"]["ABS_HAT0X"]["action"] == "select_source"  # default
    assert saved["data"]["buttons"]["BTN_TL"] == {"action": "select_source", "target": "previous"}
    assert "ds4-soft" in client.get("/profiles").text


def test_invalid_form_is_shown_again_with_the_error(client):
    form = form_of("bad", "Bad", DS4.default_profile)
    form["ABS_X.deadzone"] = "0.95"

    response = client.post("/profiles/new", data=form)

    assert response.status_code == 422
    assert "deadzone" in response.text
    assert 'value="0.95"' in response.text  # what was typed is kept


def test_edit_duplicate_and_delete(client):
    client.post(
        "/profiles/new", data={**form_of("p1", "P1", DS4.default_profile), "gamepad": "ds4"}
    )

    form = form_of("p1", "Renamed", DS4.default_profile)
    form["BTN_START.action"] = "stop"
    assert client.post("/profiles/p1", data=form, follow_redirects=False).status_code == 303
    saved = client.get("/api/input-profiles/p1").json()
    assert saved["label"] == "Renamed"
    assert saved["data"]["buttons"]["BTN_START"] == {"action": "stop"}

    copy_page = client.get("/profiles/new?copy_of=p1")
    assert 'value="p1-copy"' in copy_page.text
    assert 'value="Renamed (copy)"' in copy_page.text

    assert client.post("/profiles/p1/delete", follow_redirects=False).status_code == 303
    assert client.get("/api/input-profiles/p1").status_code == 404


def test_instance_form_sets_the_gamepad(client):
    add_node_instance(client, INSTANCE)
    client.post(
        "/profiles/new", data={**form_of("p1", "P1", DS4.default_profile), "gamepad": "ds4"}
    )

    page = client.get("/instances/panelTest")
    assert ">Built-in</option>" in page.text
    assert '<option value="p1"' in page.text

    form = {"label": "Cadreur 1", "node_id": "panelTest", "outputs": "2", "enabled": "true",
            "profile_id": "p1", "gamepad_output": "2"}  # fmt: skip
    assert client.post("/instances/panelTest", data=form, follow_redirects=False).status_code == 303
    assert client.get("/api/instances/panelTest/control").json() == {
        "profile_id": "p1",
        "output": 2,
    }
    assert 'value="p1" selected' in client.get("/instances/panelTest").text


def test_edit_page_shows_the_instances_using_it_by_label(client):
    add_node_instance(client, INSTANCE)
    client.post(
        "/profiles/new", data={**form_of("p1", "P1", DS4.default_profile), "gamepad": "ds4"}
    )
    client.put("/api/instances/panelTest/control", json={"profile_id": "p1", "output": 1})

    page = client.get("/profiles/p1").text

    assert '<a href="/instances/panelTest" title="panelTest">Cadreur 1</a>' in page
    assert 'id="id" value="p1" readonly' in page  # the id cannot change
    assert '<h1 class="os-page-header__title">P1</h1>' in page
