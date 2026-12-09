"""Source form with the drivers of the release (menu, option fields, ADR 0024)."""

import pytest
from conftest import add_node_instance
from test_catalog import FAKE, PANASONIC, catalog, post_status
from test_web_admin import SOURCE_FORM


@pytest.fixture
def reported(client):
    add_node_instance(client, {"id": "p1", "label": "P1"})
    post_status(client, "p1", catalog(PANASONIC, FAKE))
    return client


def test_menu_offers_the_drivers_of_the_release(reported):
    page = reported.get("/sources/new").text
    assert '<option value="panasonic_aw"' in page and "Panasonic AW (HTTP)" in page
    # No "none" (the Controllable box says it) and no test-only driver.
    assert '<option value="fake"' not in page and '<option value="none"' not in page
    assert '<option value="" selected></option>' in page


def test_menu_without_any_catalog(client):
    page = client.get("/sources/new").text

    assert '<option value="" selected></option>' in page and '<option value="sony_cgi"' in page


def test_controllable_without_driver_is_refused(reported):
    response = reported.post("/sources/new", data={**SOURCE_FORM, "driver": ""})
    assert response.status_code == 422
    assert "choose a driver" in response.text


def test_not_controllable_saves_no_driver(reported):
    form = {k: v for k, v in SOURCE_FORM.items() if k != "controllable"}
    response = reported.post("/sources/new", data={**form, "driver": ""}, follow_redirects=False)
    assert response.status_code == 303
    assert reported.get("/api/sources/cam1").json()["control"]["driver"] == "none"


def test_a_source_already_on_a_test_driver_keeps_it(reported):
    reported.post(
        "/api/sources",
        json={
            "id": "cam1",
            "label": "CAM 1",
            "media": {"srt_url": "srt://m"},
            "control": {"driver": "fake"},
        },
    )
    assert '<option value="fake" title="fake" selected' in reported.get("/sources/cam1").text


def test_option_fields_follow_the_driver(reported):
    form = {**SOURCE_FORM, "driver": "panasonic_aw"}
    page = reported.post("/sources/driver-options", data=form).text
    assert 'name="opt_min_interval_ms"' in page and "Empty: driver default (40)" in page
    assert '<option value="basic"' in page and "Driver default (digest)" in page

    page = reported.post("/sources/driver-options", data={**form, "driver": "fake"}).text
    assert 'name="opt_fail"' in page and "opt_min_interval_ms" not in page

    page = reported.post("/sources/driver-options", data={**form, "driver": "none"}).text
    assert "opt_" not in page


def test_options_are_saved_typed_and_empty_ones_dropped(reported):
    form = {
        **SOURCE_FORM,
        "opt_min_interval_ms": "60",
        "opt_auth": "basic",
        "opt_timeout_ms": "",
    }
    response = reported.post("/sources/new", data=form, follow_redirects=False)
    assert response.status_code == 303, response.text
    options = reported.get("/api/sources/cam1").json()["control"]["options"]
    assert options == {"min_interval_ms": 60, "auth": "basic"}

    # The edit page shows them back.
    page = reported.get("/sources/cam1").text
    assert 'name="opt_min_interval_ms" value="60"' in page
    assert '<option value="basic" selected' in page


def test_bad_option_value_is_reported(reported):
    form = {**SOURCE_FORM, "opt_min_interval_ms": "fast"}
    response = reported.post("/sources/new", data=form)
    assert response.status_code == 422
    assert "is not a valid int" in response.text
    assert 'value="fast"' in response.text  # kept for correction


def test_refused_choice_is_reported(reported):
    response = reported.post("/sources/new", data={**SOURCE_FORM, "opt_auth": "ntlm"})
    assert response.status_code == 422
    assert "one of digest, basic" in response.text


def test_driver_not_in_the_release_is_refused(reported):
    form = {**SOURCE_FORM, "driver": "panasonic_aw_http"}
    response = reported.post("/sources/new", data=form)
    assert response.status_code == 422
    assert "not in this release" in response.text
    assert "panasonic_aw_http (not in this release)" in response.text


def test_node_page_shows_its_catalog(reported):
    page = reported.get("/nodes/p1").text
    assert "Panasonic AW (HTTP)" in page and "Sony DualShock 4" in page
    assert "Reported by agent 0.1.0" in page

    add_node_instance(reported, {"id": "p2", "label": "P2"})
    assert "Not reported yet" in reported.get("/nodes/p2").text


def test_source_list_flags_a_driver_unknown_to_a_instance(reported):
    # p1 reported Panasonic and fake only: a node of another version.
    reported.post("/sources/new", data={**SOURCE_FORM, "driver": "sony_cgi"})
    full = {"position": 1, "decode": True, "view": True, "control": True}
    reported.put("/api/instances/p1/rights/cam1", json=full)
    assert "driver sony_cgi unknown on node p1" in reported.get("/sources").text
