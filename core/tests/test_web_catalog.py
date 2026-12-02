"""Source form with the drivers the nodes reported (menu, option fields)."""

import pytest
from conftest import add_node_instance
from test_catalog import FAKE, PANASONIC, catalog, post_status
from test_web_admin import SOURCE_FORM


@pytest.fixture
def reported(client):
    add_node_instance(client, {"id": "p1", "label": "P1"})
    post_status(client, "p1", catalog(PANASONIC, FAKE))
    return client


def test_menu_offers_the_reported_drivers(reported):
    page = reported.get("/sources/new").text
    assert '<option value="panasonic_aw"' in page and "Panasonic AW (HTTP)" in page
    assert '<option value="fake"' in page
    assert '<option value="none" selected' in page


def test_menu_without_any_catalog(client):
    page = client.get("/sources/new").text

    assert 'value="none" selected' in page and 'href="/drivers"' in page


def test_option_fields_follow_the_driver(reported):
    form = {**SOURCE_FORM, "driver": "panasonic_aw"}
    page = reported.post("/sources/driver-options", data=form).text
    assert 'name="opt_min_interval_ms"' in page and "Empty: driver default (40)" in page
    assert '<option value="basic"' in page and "Driver default (digest)" in page
    assert "Driver default (no)" in page  # bool option
    assert 'name="options"' not in page  # no JSON for a described driver

    page = reported.post("/sources/driver-options", data={**form, "driver": "fake"}).text
    assert "no option" in page

    page = reported.post("/sources/driver-options", data={**form, "driver": "none"}).text
    assert "opt_" not in page and 'name="options"' not in page


def test_options_are_saved_typed_and_empty_ones_dropped(reported):
    form = {
        **SOURCE_FORM,
        "opt_min_interval_ms": "60",
        "opt_auth": "basic",
        "opt_ratio": "1.5",
        "opt_tcp": "true",
        "opt_note": "",
    }
    response = reported.post("/sources/new", data=form, follow_redirects=False)
    assert response.status_code == 303, response.text
    options = reported.get("/api/sources/cam1").json()["control"]["options"]
    assert options == {"min_interval_ms": 60, "auth": "basic", "ratio": 1.5, "tcp": True}

    # The edit page shows them back.
    page = reported.get("/sources/cam1").text
    assert 'name="opt_min_interval_ms" value="60"' in page
    assert '<option value="basic" selected' in page
    assert '<option value="true" selected' in page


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


def test_unreported_driver_keeps_json_options(reported):
    form = {**SOURCE_FORM, "driver": "sony_fr7", "options": '{"x": 1}'}
    assert reported.post("/sources/new", data=form, follow_redirects=False).status_code == 303
    page = reported.get("/sources/cam1").text
    assert "sony_fr7 (not reported by any instance)" in page
    assert 'name="options"' in page


def test_node_page_shows_its_catalog(reported):
    page = reported.get("/nodes/p1").text
    assert "Panasonic AW (HTTP)" in page and "Sony DualShock 4" in page
    assert "Reported by agent 0.1.0" in page

    add_node_instance(reported, {"id": "p2", "label": "P2"})
    assert "Not reported yet" in reported.get("/nodes/p2").text


def test_source_list_flags_a_driver_unknown_to_a_instance(reported):
    reported.post("/sources/new", data={**SOURCE_FORM, "driver": "sony_fr7"})
    full = {"position": 1, "decode": True, "view": True, "control": True}
    reported.put("/api/instances/p1/rights/cam1", json=full)
    assert "driver sony_fr7 unknown on node p1" in reported.get("/sources").text
