"""Links page and link detail page."""

import time

import pytest
from conftest import add_mediamtx, add_node_instance, flat_status

from osmiracore.models import SrtSample
from osmiracore.schemas import PlayerSource, PlayerStatus
from osmiracore.services import status as heartbeat


def srt(ts, link, conn, packets, lost, dropped=0, instance=None) -> SrtSample:
    return SrtSample(
        ts=ts,
        media_instance_id="mtx",
        link=link,
        path="cam1",
        source_id="cam1",
        instance_id=instance,
        connection_id=conn,
        remote_addr="1.2.3.4:5",
        rtt_ms=5.0,
        mbps=16.0,
        link_capacity_mbps=None,
        packets=packets,
        packets_lost=lost,
        packets_retrans=lost,
        packets_dropped=dropped,
        buffer_ms=20.0,
    )


@pytest.fixture
def setup(client):
    add_mediamtx(client, "mtx", "MediaMTX régie", "http://m:9997")
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    client.post(
        "/api/sources",
        json={
            "id": "cam1",
            "label": "CAM 1",
            "media": {"path": "media_server", "media_instance_id": "mtx", "stream_id": "cam1"},
        },
    )
    client.post(
        "/api/sources",
        json={
            "id": "cam5",
            "label": "CAM 5",
            "media": {"path": "direct", "host": "192.168.105.55", "port": 2020},
        },
    )
    now = time.time()
    client.app.state.started_at = now - 60  # the Core "started" before these samples
    with client.app.state.session_factory() as session:
        session.add_all(
            [
                srt(now - 10, "source", "A", 1000, 0),
                srt(now - 5, "source", "A", 2000, 0),
                srt(now - 10, "instance", "r1", 1000, 0, instance="panelTest"),
                srt(now - 5, "instance", "r1", 2000, 50, dropped=3, instance="panelTest"),
            ]
        )
        session.commit()
        for ts, fps in ((now - 10, 50.0), (now - 5, 0.0)):
            heartbeat.record_status(
                session,
                "panelTest",
                flat_status(
                    agent_version="0.1.0",
                    player=PlayerStatus(
                        running=True,
                        sources=[
                            PlayerSource(
                                source_id="cam5",
                                state="streaming",
                                fps=fps,
                                connects=1,
                                decode_errors=0,
                            )
                        ],
                    ),
                ),
                now=ts,
            )
    return client


def test_empty_links_page(client):
    page = client.get("/links").text

    assert "No link in this period" in page
    assert "Since the Core started" in page


def test_links_page_lists_every_kind(setup):
    page = setup.get("/links").text

    assert "CAM 1 → MediaMTX régie" in page
    # Instances by their label, never their id.
    assert "MediaMTX régie → Cadreur 1" in page
    assert "CAM 5 → Cadreur 1" in page and ">direct<" in page
    assert "5.00 %" in page  # 50 lost of 1000
    assert 'class="bad">3<' in page  # dropped packets stand out
    assert "3 links" in page


def test_table_is_refreshed_for_a_live_period(setup):
    live = setup.get("/links/table?period=1h").text
    fixed = setup.get(
        "/links/table?period=custom&since=2026-01-01T00:00&until=2026-01-02T00:00"
    ).text

    assert 'hx-trigger="every 10s"' in live
    assert "hx-trigger" not in fixed
    assert "No link in this period" in fixed


def test_bad_custom_dates_fall_back_to_the_default(setup):
    page = setup.get("/links?period=custom&since=nonsense").text

    assert 'value="core" onchange="this.form.submit()" checked' in page


def test_detail_page(setup):
    page = setup.get(
        "/links/detail", params={"id": "server_instance|mtx|cam1|panelTest", "period": "1h"}
    ).text

    assert "MediaMTX régie → Cadreur 1" in page
    assert "/api/links/series?id=server_instance%7Cmtx%7Ccam1%7CpanelTest" in page
    assert 'data-chart="rtt"' in page and 'data-chart="fps"' in page
    assert "/static/uPlot.iife.min.js" in page


def test_direct_detail_has_no_srt_charts(setup):
    page = setup.get("/links/detail", params={"id": "source_instance|cam5|panelTest"}).text

    assert 'data-chart="fps"' in page
    assert 'data-chart="rtt"' not in page
    assert "No picture" in page


def test_unknown_link_is_404(setup):
    assert setup.get("/links/detail", params={"id": "source_instance|nope|x"}).status_code == 404


def test_chart_files_are_served(client):
    assert client.get("/static/uPlot.iife.min.js").status_code == 200
    assert client.get("/static/uPlot.min.css").status_code == 200
    assert "uPlot" in client.get("/static/links.js").text
