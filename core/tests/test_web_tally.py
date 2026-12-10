"""Tally page (/tally)."""

import pytest
from conftest import add_node_instance


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    for n in (1, 2):
        client.post(
            "/api/sources",
            json={"id": f"cam{n}", "label": f"CAM {n}", "media": {"srt_url": "srt://m"}},
        )
    client.put(
        "/api/instances/panelTest/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )
    return client


def test_empty_page_explains_what_to_do(client):
    assert "create one" in client.get("/tally").text


def test_page_lists_sources_and_their_instances(setup):
    page = setup.get("/tally").text

    assert 'href="/tally" aria-current="page"' in page
    assert "CAM 1" in page and "CAM 2" in page
    assert "panelTest" in page
    assert 'hx-get="/tally/table"' in page
    assert 'href="/instances/panelTest"' in page
    assert "placeholder" not in page  # help goes behind the "?"


def test_buttons_set_the_tally(setup):
    table = setup.post("/tally/set", data={"source_id": "cam1", "tally": "pgm"}).text

    assert setup.get("/api/tally").json()[0]["tally"] == "pgm"
    assert '<button type="button" class="os-tallysel__pgm"' in table
    assert 'aria-pressed="true">PGM' in table
    assert "os-table__row--saved" not in table  # a green wash would look like a tally


def test_umd_form_forces_then_clears_the_text(setup):
    table = setup.post("/tally/umd", data={"source_id": "cam1", "text": "WIDE"}).text
    assert setup.get("/api/tally").json()[0]["umd_text"] == "WIDE"
    assert table.count("os-table__row--saved") == 1

    setup.post("/tally/umd", data={"source_id": "cam1", "text": ""})
    assert setup.get("/api/tally").json()[0]["umd_text"] == "CAM 1"


def test_errors_are_shown_in_the_table(setup):
    bad = setup.post("/tally/set", data={"source_id": "cam1", "tally": "red"}).text
    unknown = setup.post("/tally/umd", data={"source_id": "nope", "text": "X"}).text

    assert 'role="alert"' in bad
    assert "nope" in unknown and 'role="alert"' in unknown
