"""MediaMTX servers as instances of module mediamtx (ADR 0019 step 5)."""

from conftest import add_mediamtx, add_node_instance

API = "http://192.168.104.253:9997"


def test_a_mediamtx_instance_read_by_the_core_has_no_node(client):
    response = add_mediamtx(client, "mtx", "MediaMTX", API + "/", api_password="secret")

    assert response.status_code == 201
    assert response.json() == {
        "id": "mtx",
        "label": "MediaMTX",
        "node_id": None,
        "module": "mediamtx",
        "outputs": 0,
        "enabled": True,
        "settings": {
            "api_url": API,
            "srt_address": "192.168.104.253:8890",
            "api_username": None,
            "password_set": True,
        },
    }


def test_mediamtx_settings_are_checked(client):
    bad_url = add_mediamtx(client, "mtx", "MediaMTX", "ftp://x")
    unknown = add_mediamtx(client, "mtx", "MediaMTX", API, typo=1)
    missing = client.post(
        "/api/instances", json={"id": "mtx", "label": "MediaMTX", "module": "mediamtx"}
    )

    assert bad_url.status_code == unknown.status_code == missing.status_code == 422
    assert "settings api_url" in str(bad_url.json())


def test_a_mediamtx_instance_has_no_outputs_and_takes_no_decoder(client):
    add_node_instance(client, {"id": "panelTest", "label": "Pi", "max_decoders": 1})
    base = {"id": "mtx", "label": "MediaMTX", "module": "mediamtx"}
    settings = {"srt_address": "192.168.104.253:8890"}

    with_outputs = client.post(
        "/api/instances", json={**base, "node_id": "panelTest", "outputs": 1, "settings": settings}
    )
    on_node = client.post(
        "/api/instances", json={**base, "node_id": "panelTest", "settings": settings}
    )

    assert with_outputs.status_code == 422
    assert on_node.status_code == 201 and on_node.json()["outputs"] == 0


def test_an_osmiracam_instance_needs_a_node_and_no_settings(client):
    no_node = client.post("/api/instances", json={"id": "cam", "label": "Cam"})
    add_node_instance(client, {"id": "panelTest", "label": "Pi"})
    settings = client.post(
        "/api/instances",
        json={"id": "cam", "label": "Cam", "node_id": "panelTest", "settings": {"x": 1}},
    )

    assert no_node.status_code == settings.status_code == 422


def test_password_is_kept_cleared_and_never_returned(client):
    add_mediamtx(client, "mtx", "MediaMTX", API, api_username="osmira", api_password="secret")
    body = {"label": "MediaMTX", "module": "mediamtx"}

    kept = client.put(
        "/api/instances/mtx", json={**body, "settings": {"api_url": API, "api_username": "osmira"}}
    )
    cleared = client.put(
        "/api/instances/mtx", json={**body, "settings": {"api_url": API, "api_password": ""}}
    )

    assert kept.json()["settings"]["password_set"] is True
    assert cleared.json()["settings"]["password_set"] is False
    assert "secret" not in kept.text + client.get("/api/instances").text


def test_the_module_of_an_instance_cannot_change(client):
    add_node_instance(client, {"id": "panelTest", "label": "Pi"})

    response = client.put(
        "/api/instances/panelTest",
        json={"label": "Pi", "module": "mediamtx", "settings": {"api_url": API}},
    )

    assert response.status_code == 409


def test_a_mediamtx_instance_takes_no_rights_and_stays_out_of_the_matrix(client):
    add_mediamtx(client, "mtx", "MediaMTX", API)
    client.post(
        "/api/sources", json={"id": "cam1", "label": "CAM1", "media": {"srt_url": "srt://x"}}
    )

    right = client.put("/api/instances/mtx/rights/cam1", json={"position": 1, "decode": True})
    matrix = client.get("/api/matrix").json()

    assert right.status_code == 409
    assert all(d["instance_id"] != "mtx" for d in matrix["destinations"])


def test_state_of_a_server_not_polled_yet(client):
    add_mediamtx(client, "mtx", "MediaMTX", API)
    add_node_instance(client, {"id": "panelTest", "label": "Pi"})

    state = client.get("/api/instances/mtx/mediamtx")
    not_mediamtx = client.get("/api/instances/panelTest/mediamtx")

    assert state.json()["reachable"] is None
    assert not_mediamtx.status_code == 404


def test_instance_page_of_a_media_server_leads_to_its_page(client):
    add_mediamtx(client, "mtx", "MediaMTX", API)

    response = client.get("/instances/mtx", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/media-servers/mtx"


def test_media_servers_read_by_the_core_are_direct_instances(client):
    add_mediamtx(client, "mtx", "MediaMTX", API)
    add_node_instance(client, {"id": "panelTest", "label": "Pi"})

    direct = client.get("/nodes/groups").text.split('aria-label="Direct instances"')[1]

    assert 'href="/media-servers/mtx"' in direct and "Not read yet" in direct


def test_the_old_list_pages_lead_to_nodes(client):
    for url in ("/instances", "/media-servers"):
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/nodes"
