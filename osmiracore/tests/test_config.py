import pytest

STATION = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 1}
CONFIG_URL = "/api/stations/panelTest/config"


def source(n: int) -> dict:
    return {
        "id": f"cam{n}",
        "label": f"CAM {n}",
        "media": {"srt_url": f"srt://192.168.104.253:8890?mode=caller&streamid=read:cam{n}"},
        "control": {"driver": "panasonic_aw", "host": f"192.168.105.5{n}", "password": "secret"},
    }


@pytest.fixture
def setup(client):
    client.post("/api/stations", json=STATION)
    for n in range(1, 6):
        client.post("/api/sources", json=source(n))
    return client


def put_right(client, n: int, position: int, **levels):
    body = {"position": position, **levels}
    return client.put(f"/api/stations/panelTest/rights/cam{n}", json=body)


def test_config_lists_decoded_sources_by_position(setup):
    put_right(setup, 1, 2, decode=True, view=True)
    put_right(setup, 2, 1, decode=True)
    put_right(setup, 3, 3)  # no decode: not sent

    config = setup.get(CONFIG_URL).json()

    assert config["station"] == STATION
    assert [(c["id"], c["position"]) for c in config["sources"]] == [("cam2", 1), ("cam1", 2)]
    cam1 = config["sources"][1]
    assert cam1["rights"] == {"decode": True, "view": True, "control": False}
    assert cam1["media"]["srt_url"].endswith("read:cam1")


def test_control_block_only_with_the_control_right(setup):
    put_right(setup, 1, 1, decode=True, view=True, control=True)
    put_right(setup, 2, 2, decode=True, view=True)

    response = setup.get(CONFIG_URL)
    cam1, cam2 = response.json()["sources"]

    assert cam1["control"] == {
        "driver": "panasonic_aw",
        "host": "192.168.105.51",
        "port": None,
        "username": None,
        "password": "secret",  # the station drives the source itself (ADR 0004)
        "options": {},
        "definition": None,  # a driver built into the agent
    }
    assert cam2["control"] is None
    assert "192.168.105.52" not in response.text  # no right: nothing about cam2's control


def test_no_control_block_for_a_source_without_driver(setup):
    setup.put(
        "/api/sources/cam1",
        json={"label": "CAM 1", "media": source(1)["media"], "control": {"driver": "none"}},
    )
    put_right(setup, 1, 1, decode=True, view=True, control=True)

    assert setup.get(CONFIG_URL).json()["sources"][0]["control"] is None


def test_input_block_defaults_to_the_built_in_profile(setup):
    assert setup.get(CONFIG_URL).json()["input"] == {"output": 1, "profile": None}


def test_empty_config(setup):
    config = setup.get(CONFIG_URL).json()

    assert config["sources"] == []
    assert config["version"].startswith("sha256:")


def test_unknown_station_is_404(client):
    assert client.get("/api/stations/nope/config").status_code == 404


def test_version_is_stable_without_changes(setup):
    put_right(setup, 1, 1, decode=True)

    first = setup.get(CONFIG_URL)
    second = setup.get(CONFIG_URL)

    assert first.json()["version"] == second.json()["version"]
    assert first.headers["ETag"] == f'"{first.json()["version"]}"'


def version(client) -> str:
    return client.get(CONFIG_URL).json()["version"]


def test_version_changes_with_rights(setup):
    put_right(setup, 1, 1, decode=True)
    before = version(setup)

    put_right(setup, 2, 2, decode=True)

    assert version(setup) != before


def test_version_changes_when_a_source_changes(setup):
    put_right(setup, 1, 1, decode=True)
    before = version(setup)

    body = source(1)
    del body["id"]
    body["media"]["latency_ms"] = 40
    setup.put("/api/sources/cam1", json=body)

    assert version(setup) != before


def test_unrelated_changes_keep_the_version(setup):
    put_right(setup, 1, 1, decode=True)
    before = version(setup)

    # cam5 is not on this station; another station gets rights.
    body = source(5)
    del body["id"]
    body["label"] = "OTHER"
    setup.put("/api/sources/cam5", json=body)
    setup.post("/api/stations", json={"id": "other", "label": "Other"})
    setup.put("/api/stations/other/rights/cam1", json={"position": 1, "decode": True})

    assert version(setup) == before


def test_if_none_match_returns_304(setup):
    put_right(setup, 1, 1, decode=True)
    etag = setup.get(CONFIG_URL).headers["ETag"]

    unchanged = setup.get(CONFIG_URL, headers={"If-None-Match": etag})
    put_right(setup, 2, 2, decode=True)
    changed = setup.get(CONFIG_URL, headers={"If-None-Match": etag})

    assert unchanged.status_code == 304
    assert unchanged.content == b""
    assert changed.status_code == 200


def test_no_global_source_limit(setup):
    # Only the station's own capacity limits decoding.
    setup.put("/api/stations/panelTest", json={"label": "Big", "max_decoders": 40})
    for n in range(6, 31):
        setup.post("/api/sources", json=source(n))
    for n in range(1, 31):
        assert put_right(setup, n, n * 10, decode=True, view=True).status_code == 200

    assert len(setup.get(CONFIG_URL).json()["sources"]) == 30
