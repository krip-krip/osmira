"""Source path: a media server or direct (caller / listener), computed
SRT URL, override and back, live media list from MediaMTX."""

import httpx2
import pytest
from conftest import add_mediamtx, add_node_instance, instance_config, put_mediamtx

from osmiracore.services.srt import SrtCollector

API = "http://192.168.104.253:9997"
MTX_PATH = {"path": "media_server", "media_instance_id": "mtx", "stream_id": "cam1"}


class FakeMediaMTX:
    def __init__(self) -> None:
        self.down = False

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("connection refused")
        if request.url.path == "/v3/info":
            return httpx2.Response(200, json={"version": "v1.21.4"})
        if request.url.path == "/v3/srtconns/list":
            return httpx2.Response(200, json={"items": []})
        if request.url.path == "/v3/config/global/get":
            return httpx2.Response(
                200, json={"srt": True, "srtAddress": ":8890", "apiAddress": ":9997"}
            )
        if request.url.path == "/v3/paths/list":
            return httpx2.Response(
                200,
                json={
                    "items": [
                        {
                            "name": "cam2",
                            "ready": True,
                            "source": {"type": "srtSource"},
                            "readers": [{}],
                            "tracks2": [
                                {"codec": "H265", "codecProps": {"width": 1920, "height": 1080}}
                            ],
                        },
                        {
                            "name": "cam1",
                            "ready": True,
                            "source": {"type": "srtSource"},
                            "readers": [],
                            "tracks2": [
                                {"codec": "H265", "codecProps": {"width": 1920, "height": 1080}}
                            ],
                        },
                        {
                            "name": "program",
                            "ready": False,
                            "source": None,
                            "readers": [],
                            "tracks2": [],
                        },
                    ]
                },
            )
        return httpx2.Response(404)


@pytest.fixture
def mtx(client):
    """A media server 'mtx' and a fake MediaMTX behind it."""
    fake = FakeMediaMTX()
    client.app.state.http = httpx2.AsyncClient(transport=httpx2.MockTransport(fake.handler))
    add_mediamtx(client, "mtx", "MediaMTX", API)
    return fake


def collect(client, fake) -> None:
    """One periodic read of the Core (direct), against the fake MediaMTX."""
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(fake.handler))
    collector = SrtCollector(client.app.state.session_factory, http, interval_s=5, retention_days=7)
    client.app.state.srt_collector = collector
    client.portal.call(collector.collect_once)


def create(client, source_id: str = "cam1", **media):
    return client.post(
        "/api/sources", json={"id": source_id, "label": source_id.upper(), "media": media}
    )


def media(client, source_id: str = "cam1") -> dict:
    return client.get(f"/api/sources/{source_id}").json()["media"]


# --- computed URL ------------------------------------------------------------


def test_media_server_srt_address_defaults_to_the_api_host(client, mtx):
    settings = client.get("/api/instances/mtx").json()["settings"]
    assert settings["srt_address"] == "192.168.104.253:8890"


def test_url_from_a_media_server(client, mtx):
    assert create(client, **MTX_PATH).status_code == 201

    m = media(client)

    assert m["srt_url"] == "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1"
    assert m["srt_url_computed"] == m["srt_url"]
    assert m["srt_url_overridden"] is False


@pytest.mark.parametrize(
    ("params", "url"),
    [
        (
            {"mode": "caller", "host": "192.168.105.51", "port": 2020},
            "srt://192.168.105.51:2020?mode=caller",
        ),
        ({"mode": "listener", "port": 9000}, "srt://:9000?mode=listener"),
        (
            {"mode": "listener", "host": "10.7.1.30", "port": 9000},
            "srt://10.7.1.30:9000?mode=listener",
        ),
    ],
)
def test_url_direct_from_the_source(client, params, url):
    assert create(client, path="direct", **params).status_code == 201

    assert media(client)["srt_url"] == url


@pytest.mark.parametrize(
    "bad",
    [
        {"path": "media_server", "stream_id": "cam1"},  # no server
        {"path": "media_server", "media_instance_id": "mtx"},  # no stream_id
        {"path": "direct", "mode": "caller", "port": 2020},  # caller without host
        {"path": "direct", "mode": "listener"},  # no port
        {**MTX_PATH, "stream_id": "cam 1"},
    ],
)
def test_incomplete_path_is_refused(client, mtx, bad):
    assert create(client, **bad).status_code == 422


def test_unknown_media_server_is_404(client):
    assert (
        create(client, path="media_server", media_instance_id="nope", stream_id="cam1").status_code
        == 404
    )


# --- override and back -------------------------------------------------------


def test_override_then_back_to_the_computed_url(client, mtx):
    create(client, **MTX_PATH, srt_url="srt://10.0.0.1:8890?streamid=read:cam1")
    overridden = media(client)

    client.put("/api/sources/cam1", json={"label": "CAM1", "media": MTX_PATH})  # no srt_url
    back = media(client)

    assert overridden["srt_url"] == "srt://10.0.0.1:8890?streamid=read:cam1"
    assert overridden["srt_url_overridden"] is True
    assert (
        overridden["srt_url_computed"]
        == "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1"
    )
    assert back["srt_url"] == back["srt_url_computed"]
    assert back["srt_url_overridden"] is False


def test_sending_back_the_computed_url_is_not_an_override(client, mtx):
    create(client, **MTX_PATH)
    m = media(client)
    body = {k: m[k] for k in ("path", "media_instance_id", "stream_id", "srt_url", "latency_ms")}

    client.put("/api/sources/cam1", json={"label": "CAM1", "media": body})

    assert media(client)["srt_url_overridden"] is False


def test_override_works_in_every_mode(client):
    create(client, path="direct", mode="listener", port=9000, srt_url="srt://:9001?mode=listener")

    assert media(client)["srt_url"] == "srt://:9001?mode=listener"
    assert media(client)["srt_url_computed"] == "srt://:9000?mode=listener"


# --- media server changes ----------------------------------------------------


def test_sources_follow_a_new_srt_address(client, mtx):
    create(client, "cam1", **MTX_PATH)
    create(
        client,
        "cam2",
        **{**MTX_PATH, "stream_id": "cam2"},
        srt_url="srt://fixed:1?streamid=read:cam2",
    )

    put_mediamtx(client, "mtx", "MediaMTX", API, srt_address="100.64.0.1:8890")

    assert (
        media(client, "cam1")["srt_url"] == "srt://100.64.0.1:8890?mode=caller&streamid=read:cam1"
    )
    assert media(client, "cam2")["srt_url"] == "srt://fixed:1?streamid=read:cam2"  # override kept


def test_config_sends_the_effective_url_only(client, mtx):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    create(client, **MTX_PATH)
    client.put(
        "/api/instances/panelTest/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )

    sent = instance_config(client.get("/api/nodes/panelTest/config").json())["sources"][0]["media"]

    assert sent == {
        "type": "srt",
        "srt_url": "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1",
        "latency_ms": 20,
        "codec": None,
    }


def test_a_used_media_server_cannot_be_deleted(client, mtx):
    create(client, **MTX_PATH)

    refused = client.delete("/api/instances/mtx")
    client.delete("/api/sources/cam1")
    accepted = client.delete("/api/instances/mtx")

    assert refused.status_code == 409 and "cam1" in refused.json()["detail"]
    assert accepted.status_code == 204


# --- live media list ---------------------------------------------------------


def test_exposed_media_read_live(client, mtx):
    create(client, **MTX_PATH)

    found = client.get("/api/instances/mtx/mediamtx/paths").json()

    assert found["reachable"] is True
    assert found["srt_address_detected"] == "192.168.104.253:8890"
    assert [p["name"] for p in found["paths"]] == ["cam1", "cam2", "program"]
    cam1, cam2 = found["paths"][0], found["paths"][1]
    assert cam1["sources"] == ["cam1"] and cam1["codec"] == "hevc" and cam1["width"] == 1920
    assert cam2["readers"] == 1 and cam2["sources"] == []


def test_exposed_media_of_an_unreachable_server(client, mtx):
    mtx.down = True

    found = client.get("/api/instances/mtx/mediamtx/paths").json()

    assert found["reachable"] is False and "ConnectError" in found["error"]


# --- pages -------------------------------------------------------------------


def test_new_source_form_asks_the_label_not_the_id(client, mtx):
    page = client.get("/sources/new").text

    assert 'name="id"' not in page  # generated by the Core (ADR 0023)
    assert page.index('name="label"') < page.index('name="path"')
    assert 'value="direct" checked' in page  # direct from the sender by default
    from_server = client.get("/sources/new?path=media_server").text
    assert 'value="media_server" checked' in from_server
    assert ">MediaMTX</option>" in from_server
    assert 'name="stream_id"' in from_server and ">Stream ID<" in from_server


def test_path_block_shows_the_computed_url(client, mtx):
    from_server = client.post(
        "/sources/path",
        data={"path": "media_server", "media_instance_id": "mtx", "stream_id": "cam2"},
    )
    listener = client.post(
        "/sources/path",
        data={"path": "direct", "direct_mode": "listener", "direct_port": "9000"},
    )
    overridden = client.post("/sources/path", data={"path": "direct", "srt_url": "srt://x:1"})

    assert "srt://192.168.104.253:8890?mode=caller&amp;streamid=read:cam2" in from_server.text
    assert "srt://:9000?mode=listener" in listener.text
    assert "only one instance" in listener.text  # listener caveat, in its "?"
    assert "Override active" in overridden.text
    assert "Incomplete settings: no URL yet." in overridden.text


def test_create_a_source_from_a_media_server_with_the_form(client, mtx):
    form = {
        "id": "cam1",
        "label": "CAM 1",
        "path": "media_server",
        "media_instance_id": "mtx",
        "stream_id": "cam1",
        "latency_ms": "20",
        "driver": "none",
        "options": "{}",
    }

    response = client.post("/sources/new", data=form, follow_redirects=False)

    assert response.status_code == 303
    assert media(client)["srt_url"] == "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1"


def test_path_options_come_from_mediamtx(client, mtx):
    options = client.get("/media-servers/mtx/path-options").text

    assert '<option value="cam1">' in options and "HEVC 1920x1080" in options
    assert '3 paths on <span title="mtx">MediaMTX</span>' in options


def test_exposed_media_page_offers_to_create_sources(client, mtx):
    create(client, **MTX_PATH)
    collect(client, mtx)  # the page shows the Core's last read, never a live one

    page = client.get("/media-servers/mtx").text

    assert "cam1" in page and "cam2" in page
    assert page.count("Create source") == 2  # cam2 and program, not cam1 (already used)
    assert "/sources/new?path=media_server&amp;media_instance_id=mtx&amp;stream_id=cam2" in page


def test_prefilled_source_form(client, mtx):
    page = client.get(
        "/sources/new?path=media_server&media_instance_id=mtx&stream_id=cam2&id=cam2&label=CAM2"
    ).text

    assert 'value="cam2"' in page
    assert "streamid=read:cam2" in page


def test_detect_button(client, mtx):
    response = client.post("/media-servers/detect", data={"api_url": API})

    assert 'value="192.168.104.253:8890"' in response.text
    assert "detected in MediaMTX" in response.text


def test_deleting_a_used_server_from_the_page_explains_why(client, mtx):
    create(client, **MTX_PATH)

    response = client.post("/media-servers/mtx/delete")

    assert response.status_code == 422
    assert "used by sources “CAM1” (cam1)" in response.text


def test_path_list_loader_has_its_own_target(client, mtx):
    """htmx attributes are inherited: without its own target, the path list
    would replace the whole Path block (seen in a real browser)."""
    page = client.get("/sources/new?path=media_server").text
    loader = page[
        page.index('id="path-options"') : page.index("</span>", page.index('id="path-options"'))
    ]

    assert 'hx-target="this"' in loader
