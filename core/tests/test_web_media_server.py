"""One page per media server (ADR 0027): its settings and, under them, its
exposed media, the only part reloaded every 5 s, with the origin of each path
and the state of the pulled ones."""

import pytest
from conftest import add_mediamtx, add_node_instance
from test_pulled_sources import SRT, URL6, URL7, report, source


@pytest.fixture
def mtx(client):
    """A MediaMTX server read through the agent of node mtx-pc."""
    client.post("/api/nodes", json={"id": "mtx-pc", "label": "PC MediaMTX", "max_decoders": 0})
    client.post(
        "/api/instances",
        json={
            "id": "mtx",
            "label": "MediaMTX",
            "module": "mediamtx",
            "node_id": "mtx-pc",
            "settings": {"srt_address": SRT},
        },
    )
    return client


def page(client) -> str:
    return client.get("/media-servers/mtx").text


def section(client) -> str:
    return client.get("/media-servers/mtx/exposed").text


def test_settings_and_exposed_media_on_one_page(mtx):
    report(mtx, {}, ["cam1"])

    html = page(mtx)

    assert 'name="label"' in html and 'id="exposed-media"' in html
    assert "cam1" in html  # the section is in the first answer, no wait
    # Only the section reloads itself; the form never does.
    assert html.count('hx-trigger="every 5s"') == 1
    start = '<form method="post" class="os-stack media-server-form">'
    form = html.split(start)[1].split("</form>")[0]
    assert "every 5s" not in form


def test_the_old_exposed_media_page_leads_to_the_section(mtx):
    response = mtx.get("/media-servers/mtx/media", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/media-servers/mtx#exposed-media"


def test_origin_and_pull_state_of_each_path(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    mtx.post("/api/sources", json=source("cam7", "cam7", URL7))
    mtx.post("/api/sources", json=source("cam8", "cam8", URL7.replace("57", "58")))
    report(
        mtx,
        {
            "cam6": {"state": "readded", "error": None, "readded": 2, "last_readded": "t1"},
            "cam7": {"state": "conflict", "error": None, "readded": 0, "last_readded": None},
        },
        ["cam1", "cam6", "cam7"],
    )

    html = section(mtx)

    rows = [r for r in html.split("<tr>")[2:]]
    names = [r.split('<td class="os-mono">')[1].split("<")[0] for r in rows]
    assert names == ["cam1", "cam6", "cam7", "cam8"]  # sorted, pulled and missing included
    cam1, cam6, cam7, cam8 = rows
    assert "MediaMTX config" in cam1 and "Create source" in cam1
    assert "Osmira" in cam6 and "Re-added ×2" in cam6 and URL6.replace("&", "&amp;") in cam6
    assert "MediaMTX config" in cam7 and "Conflict" in cam7
    assert "Osmira" in cam8 and "Pending" in cam8 and "Absent" in cam8


def test_old_data_is_flagged(mtx):
    report(mtx, {}, ["cam1"])
    mtx.app.state.srt_collector.states["mtx"].read_at -= 600

    html = section(mtx)

    assert "os-alert--warning" in html and "Last data" in html


def test_an_unreadable_server_says_why(mtx):
    html = section(mtx)

    assert "os-alert--danger" in html and "no report from the agent" in html


def test_form_follows_the_design_system(mtx):
    html = page(mtx)

    assert "placeholder=" not in html  # help goes through the "?"
    assert 'class="os-info"' in html
    assert "<small>" not in html  # no help line under fields


# --- pulled sources in the web interface (ADR 0027 step 3b) ---------------------------


def test_create_pulled_source_only_through_an_agent(mtx):
    add_mediamtx(mtx, "direct", "Direct", "http://192.168.104.253:9997")

    agent = page(mtx)
    direct = mtx.get("/media-servers/direct").text

    link = "/sources/new?path=media_server&amp;media_instance_id=mtx&amp;pull=true"
    assert "Create pulled source" in agent and link in agent
    assert "Create pulled source</a>" not in direct


def test_the_pulled_source_form(mtx):
    html = mtx.get("/sources/new?path=media_server&media_instance_id=mtx&pull=true").text

    assert 'name="pulled" value="true" checked' in html
    assert 'name="pull_url"' in html and "placeholder=" not in html


def test_a_server_read_directly_cannot_pull_in_the_form(mtx):
    add_mediamtx(mtx, "direct", "Direct", "http://192.168.104.253:9997")

    html = mtx.get("/sources/new?path=media_server&media_instance_id=direct&pull=true").text

    assert 'name="pulled" value="true"  disabled' in html
    assert "read directly by the Core" in html and 'name="pull_url"' not in html


def test_sources_page_columns_badges_and_delete(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    mtx.post("/api/sources", json=source("cam1", "cam1"))

    html = mtx.get("/sources").text

    assert "<th>PTZ control</th>" in html and "Not controllable" in html
    assert "Not a camera" not in html and "<th>Camera</th>" not in html
    assert "Pulled" in html and "Pending" in html  # no report from the agent yet
    assert html.count('class="os-btn os-btn--danger os-btn--sm"') == 2
    assert 'action="/sources/cam6/delete"' in html and "confirm(this.dataset.confirm)" in html


def test_confirmations_name_who_reads_a_pulled_source(mtx):
    mtx.post("/api/sources", json=source("cam6", "cam6", URL6))
    add_node_instance(mtx, {"id": "panelTest", "label": "Poste 1"})
    mtx.put(
        "/api/instances/panelTest/rights/cam6", json={"position": 1, "decode": True, "view": True}
    )
    mtx.put("/api/instances/panelTest/outputs/1/selection", json={"source_id": "cam6"})

    listing = mtx.get("/sources").text
    form = mtx.get("/sources/cam6").text

    note = "Path cam6 is removed from MediaMTX: read by Poste 1; shown on Poste 1 output 1."
    assert note in listing  # delete button of the row
    assert note in form and "Stop pulling CAM6?" in form  # unchecking the box
    assert 'data-pull-path="cam6"' in form


def test_a_source_that_is_not_pulled_keeps_the_simple_confirmation(mtx):
    mtx.post("/api/sources", json=source("cam1", "cam1"))

    form = mtx.get("/sources/cam1").text

    assert "Delete CAM1? Its instance rights and matrix selections go with it." in form
    assert "data-pull-path" not in form and "removed from" not in form
