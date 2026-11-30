"""Admin pages: sources, stations, rights. Same rules as the REST API."""

import pytest

SOURCE_FORM = {
    "id": "cam1",
    "label": "CAM 1",
    "via": "direct",  # with an imposed URL below
    "srt_url": "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1",
    "latency_ms": "20",
    "codec": "hevc",
    "width": "1920",
    "height": "1080",
    "fps": "50",
    "controllable": "true",
    "driver": "panasonic_aw",
    "host": "192.168.105.51",
    "port": "80",
    "username": "admin",
    "password": "secret",
    "options": "{}",
}


def source(client, source_id: str = "cam1") -> dict:
    return client.get(f"/api/sources/{source_id}").json()


# --- sources ------------------------------------------------------------------


def test_create_source_from_the_form(client):
    response = client.post("/sources/new", data=SOURCE_FORM, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/sources"
    created = source(client)
    assert created["media"]["latency_ms"] == 20
    assert created["control"]["port"] == 80
    assert created["control"]["password_set"] is True
    page = client.get("/sources").text
    assert "CAM 1" in page and "secret" not in page


def test_unchecked_controllable_saves_no_driver(client):
    form = {k: v for k, v in SOURCE_FORM.items() if k != "controllable"}  # unchecked box

    client.post("/sources/new", data=form)

    assert source(client)["control"]["driver"] == "none"
    page = client.get("/sources/cam1").text
    assert 'name="controllable" value="true" >' in page  # shown unchecked


def test_controllable_source_shows_checked(client):
    client.post("/sources/new", data=SOURCE_FORM)

    assert 'name="controllable" value="true" checked' in client.get("/sources/cam1").text


def test_invalid_source_form_shows_errors_and_keeps_input(client):
    bad = {**SOURCE_FORM, "id": "cam 1", "srt_url": "rtsp://x", "options": "{bad"}

    response = client.post("/sources/new", data=bad)

    assert response.status_code == 422
    assert "not valid JSON" in response.text
    assert 'value="CAM 1"' in response.text  # what was typed is kept
    assert client.get("/api/sources").json() == []


def test_invalid_fields_are_all_reported(client):
    bad = {**SOURCE_FORM, "id": "cam 1", "srt_url": "rtsp://x"}

    response = client.post("/sources/new", data=bad)

    assert response.status_code == 422
    assert "id:" in response.text
    assert "media srt_url:" in response.text


def test_duplicate_source_is_refused(client):
    client.post("/sources/new", data=SOURCE_FORM)

    response = client.post("/sources/new", data=SOURCE_FORM)

    assert response.status_code == 422
    assert "already exists" in response.text


def test_edit_page_never_shows_the_password(client):
    client.post("/sources/new", data=SOURCE_FORM)

    page = client.get("/sources/cam1").text

    assert "secret" not in page
    assert "unchanged (set)" in page
    assert 'value="192.168.105.51"' in page


def test_edit_keeps_password_when_left_empty(client):
    client.post("/sources/new", data=SOURCE_FORM)

    form = {**SOURCE_FORM, "label": "WIDE", "password": ""}
    response = client.post("/sources/cam1", data=form, follow_redirects=False)

    assert response.status_code == 303
    assert source(client)["label"] == "WIDE"
    assert source(client)["control"]["password_set"] is True


def test_edit_can_clear_the_password(client):
    client.post("/sources/new", data=SOURCE_FORM)

    client.post("/sources/cam1", data={**SOURCE_FORM, "password": "", "clear_password": "on"})

    assert source(client)["control"]["password_set"] is False


def test_delete_source(client):
    client.post("/sources/new", data=SOURCE_FORM)

    response = client.post("/sources/cam1/delete", follow_redirects=False)

    assert response.status_code == 303
    assert client.get("/api/sources/cam1").status_code == 404


def test_unknown_source_page_is_404(client):
    assert client.get("/sources/nope").status_code == 404


# --- stations -----------------------------------------------------------------

STATION_FORM = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": "4", "outputs": "1"}


def test_create_station_then_go_to_its_rights(client):
    response = client.post("/stations/new", data=STATION_FORM, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/stations/panelTest/rights"
    assert client.get("/api/stations/panelTest").json()["label"] == "Cadreur 1"


def test_station_list_shows_capacity(client):
    client.post("/stations/new", data=STATION_FORM)

    page = client.get("/stations").text

    assert "Cadreur 1" in page and "0 / 4" in page


def test_edit_station_and_refuse_bad_values(client):
    client.post("/stations/new", data=STATION_FORM)

    ok = client.post("/stations/panelTest", data={**STATION_FORM, "outputs": "2"})
    bad = client.post("/stations/panelTest", data={**STATION_FORM, "outputs": "0"})

    assert ok.status_code == 200  # after the redirect
    assert client.get("/api/stations/panelTest").json()["outputs"] == 2
    assert bad.status_code == 422
    assert "outputs:" in bad.text


def test_delete_station(client):
    client.post("/stations/new", data=STATION_FORM)

    client.post("/stations/panelTest/delete")

    assert client.get("/api/stations/panelTest").status_code == 404


# --- rights -------------------------------------------------------------------


@pytest.fixture
def setup(client):
    client.post("/stations/new", data={**STATION_FORM, "max_decoders": "1"})
    for n in (1, 2):
        client.post("/sources/new", data={**SOURCE_FORM, "id": f"cam{n}", "label": f"CAM {n}"})
    return client


def save_right(client, source_id: str, **fields):
    return client.post(f"/stations/panelTest/rights/{source_id}", data=fields)


def test_rights_page_lists_every_source(setup):
    page = setup.get("/stations/panelTest/rights").text

    assert "CAM 1" in page and "CAM 2" in page
    assert "Decoding <strong>0</strong> of 1" in page
    assert page.count(">Add<") == 2


def test_add_a_right(setup):
    response = save_right(setup, "cam1", position="1", decode="on", view="on")

    assert response.status_code == 200
    assert 'id="rights"' in response.text and "<html" not in response.text
    rights = setup.get("/api/stations/panelTest/rights").json()
    assert rights == [
        {"source_id": "cam1", "position": 1, "decode": True, "view": True, "control": False}
    ]


def test_refused_right_shows_the_reason_and_keeps_input(setup):
    save_right(setup, "cam1", position="1", decode="on")

    full = save_right(setup, "cam2", position="2", decode="on")  # capacity is 1
    nested = save_right(setup, "cam2", position="2", view="on")  # view without decode
    taken = save_right(setup, "cam2", position="1")  # position used by cam1

    assert "can decode at most 1" in full.text
    assert "&#39;view&#39; requires &#39;decode&#39;" in nested.text
    assert "already used by &#39;cam1&#39;" in taken.text
    assert 'value="1"' in taken.text
    assert len(setup.get("/api/stations/panelTest/rights").json()) == 1


def test_remove_a_right(setup):
    save_right(setup, "cam1", position="1", decode="on")

    response = setup.post("/stations/panelTest/rights/cam1/delete")

    assert response.status_code == 200
    assert setup.get("/api/stations/panelTest/rights").json() == []


def test_rights_change_reaches_the_station(setup):
    with setup.stream("GET", "/api/stations/panelTest/events") as stream:
        lines = stream.iter_lines()
        while next(lines) != "":  # skip the initial state event
            pass

        save_right(setup, "cam1", position="1", decode="on", view="on")

        assert next(lines) == "event: config_changed"
