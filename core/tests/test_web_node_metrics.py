"""Instance system page."""

import re
import time

import pytest
from conftest import add_node_instance, flat_status

from osmiracore.schemas import NodeStatusIn, PlayerSource, PlayerStatus
from osmiracore.services import status as heartbeat


def status(cma: int, temp: float, throttled: int) -> NodeStatusIn:
    return flat_status(
        agent_version="0.1.0",
        player=PlayerStatus(running=True, sources=[PlayerSource(source_id="cam1", fps=50.0)]),
        metrics={
            "cpu_pct": 40.0,
            "temp_c": temp,
            "cma_free_mb": cma,
            "cma_total_mb": 512,
            "throttled": throttled,
            "uptime_s": 3600,
            "mem_available_mb": 430,
            "mem_total_mb": 905,
            "net": {"eth0": {"rx_mbps": 64.0, "tx_mbps": 1.0}},
        },
    )


@pytest.fixture
def setup(client):
    add_node_instance(client, {"id": "panelTest", "label": "Cadreur 1"})
    client.app.state.started_at = time.time() - 60
    return client


def test_instance_without_figures(setup):
    page = setup.get("/nodes/panelTest/metrics").text

    assert "No system figures in this period" in page
    assert 'data-chart="cma"' not in page and 'data-chart="memory"' in page


def test_cards_and_alerts(setup):
    with setup.app.state.session_factory() as session:
        heartbeat.record_status(session, "panelTest", status(cma=20, temp=72.0, throttled=0x50005))

    page = setup.get("/nodes/panelTest/metrics").text

    assert "under-voltage" in page  # power card, bad
    assert "<strong>20 MB</strong>" in page and "card warn" in page  # CMA below 32 MB
    assert "72.0 °C" in page
    assert "/api/nodes/panelTest/metrics?since=" in page
    assert "/static/node_metrics.js" in page


def windows_status() -> NodeStatusIn:
    """What a Windows node sends (ADR 0025): no power, temperature nor CMA."""
    return flat_status(
        agent_version="0.1.0",
        metrics={
            "cpu_pct": 3.2,
            "cpu_core_max_pct": 97.0,
            "cpu_mhz": 3601,
            "load1": None,
            "temp_c": None,
            "throttled": None,
            "cma_total_mb": None,
            "cma_free_mb": None,
            "mem_available_mb": 27883,
            "mem_total_mb": 32608,
            "uptime_s": 3600,
            "processes": {
                "mediamtx": {"cpu_pct": None, "rss_mb": None},
                "agent": {"cpu_pct": 0.3, "rss_mb": 44.8},
            },
        },
    )


def test_figures_the_node_does_not_measure_are_hidden(setup):
    with setup.app.state.session_factory() as session:
        heartbeat.record_status(session, "panelTest", windows_status())

    page = setup.get("/nodes/panelTest/metrics").text

    for hidden in (
        "<span>Power</span>",
        "<span>Temperature</span>",
        "<span>CMA free</span>",
        "load ",
    ):
        assert hidden not in page
    assert "busiest core 97.0 %" in page
    assert re.search(r'card warn">\s*<span>CPU', page)  # one core saturated
    assert "3 601 MHz" in page
    # Each followed program has its card; empty means not running.
    assert "<span>mediamtx</span>" in page and "not running" in page
    assert "<span>Agent</span>" in page and "44.8 MB" in page


def test_a_pi_keeps_every_card(setup):
    with setup.app.state.session_factory() as session:
        heartbeat.record_status(session, "panelTest", status(cma=200, temp=50.0, throttled=0))

    page = setup.get("/nodes/panelTest/metrics").text

    for shown in ("<span>Power</span>", "<span>Temperature</span>", "<span>CMA free</span>"):
        assert shown in page


def test_link_from_the_nodes_page(setup):
    assert 'href="/nodes/panelTest/metrics"' in setup.get("/nodes/groups").text


def test_unknown_instance_is_404(client):
    assert client.get("/instances/nope/metrics").status_code == 404
