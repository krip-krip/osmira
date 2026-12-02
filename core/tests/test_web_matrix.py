import pytest
from conftest import add_node_instance, node_status

INSTANCE = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 2}


@pytest.fixture
def setup(client):
    add_node_instance(client, INSTANCE)
    for n in (1, 2, 3):
        client.post(
            "/api/sources",
            json={"id": f"cam{n}", "label": f"CAM {n}", "media": {"srt_url": "srt://m"}},
        )
    for n in (1, 2):
        client.put(
            f"/api/instances/panelTest/rights/cam{n}",
            json={"position": n, "decode": True, "view": True},
        )
    return client


def select(client, source_id: str, output: int = 1):
    form = {"instance_id": "panelTest", "output": str(output), "source_id": source_id}
    return client.post("/matrix/select", data=form)


def test_overview_shows_the_routing_grid_for_now(client):
    page = client.get("/").text

    assert 'hx-get="/matrix/grid"' in page
    assert '<a class="os-nav__item" href="/" aria-current="page">Overview</a>' in page


def test_sidebar_follows_the_design_system_order(client):
    page = client.get("/matrix").text
    items = ["Overview", "Routing", "Sources", "Nodes", "Tally and UMD", "Drivers"]
    items += ["Metrics", "Core setup", "API"]

    positions = [page.index(f">{item}</a>") for item in items]

    assert positions == sorted(positions)
    assert 'href="/matrix" aria-current="page">Routing</a>' in page
    assert ">Instances</a>" not in page and ">Media servers</a>" not in page


def test_core_setup_shows_the_settings_read_only(client):
    page = client.get("/setup").text

    assert 'aria-current="page">Core setup</a>' in page
    assert "OSMIRACORE_ONLINE_TIMEOUT_S" in page and "15.0 s" in page
    assert "os-field--readonly" in page and "placeholder" not in page


def test_static_files_are_served(client):
    assert "htmx" in client.get("/static/htmx.min.js").text
    assert client.get("/static/style.css").status_code == 200


def test_static_links_carry_a_version(client):
    """A changed style sheet is reloaded by the browser, not taken from its cache."""
    page = client.get("/matrix").text

    assert "/static/style.css?v=" in page and "/static/htmx.min.js?v=" in page
    assert client.get("/static/style.css?v=x").status_code == 200


def test_empty_matrix_explains_what_to_do(client):
    page = client.get("/matrix").text

    assert "No source yet" in page and "/sources/new" in page
    assert "No instance yet" in page and "/instances/new" in page


def test_matrix_shows_sources_and_destinations(setup):
    page = setup.get("/matrix").text

    for label in ("CAM 1", "CAM 2", "CAM 3", "Cadreur 1"):
        assert label in page
    assert page.count("out 1") >= 1 and page.count("out 2") >= 1
    # cam3: no view right -> disabled cells, no button for it
    assert '"source_id": "cam3"' not in page
    assert page.count('<span class="cell forbidden" title') == 2  # 2 outputs


def test_click_selects_and_returns_the_grid(setup):
    response = select(setup, "cam2", output=2)

    assert response.status_code == 200
    assert 'id="grid"' in response.text
    assert "<html" not in response.text  # fragment only
    # No instance reports it yet: asked, not acknowledged.
    assert response.text.count('<button class="cell pending"') == 1
    outputs = setup.get("/api/instances/panelTest/outputs").json()
    assert outputs == [{"output": 1, "source_id": None}, {"output": 2, "source_id": "cam2"}]


def test_refused_selection_shows_the_reason(setup):
    response = select(setup, "cam3")

    assert response.status_code == 200
    assert "no &#39;view&#39; right" in response.text or "no 'view' right" in response.text
    assert setup.get("/api/instances/panelTest/outputs").json()[0]["source_id"] is None


def test_click_sends_the_event_to_the_instance(setup):
    with setup.stream("GET", "/api/nodes/panelTest/events") as stream:
        lines = stream.iter_lines()
        while next(lines) != "":  # skip the initial state event
            pass

        select(setup, "cam1")

        assert next(lines) == "event: select"
        assert next(lines) == 'data: {"instance": "panelTest", "output": 1, "source_id": "cam1"}'


def test_grid_fragment_is_polled(setup):
    grid = setup.get("/matrix/grid").text

    assert 'hx-trigger="every 1s"' in grid
    assert '<button class="cell pending"' not in grid


def test_grid_is_polled_faster_while_an_online_instance_acknowledges(setup):
    """Orange cell of an online instance: reloaded every 300 ms, so the
    acknowledgement (about 0.2 s) shows without waiting for the next second."""
    status = node_status("panelTest", {"agent_version": "0.1.0"})
    assert setup.post("/api/nodes/panelTest/status", json=status).status_code == 204
    response = select(setup, "cam1")
    grid = setup.get("/matrix/grid").text

    for fragment in (response.text, grid):
        assert 'hx-trigger="every 300ms"' in fragment
        assert fragment.count('<button class="cell pending"') == 1


def test_offline_instance_does_not_speed_the_polling_up(setup):
    """Nobody can acknowledge: the orange cell stays, the grid stays at 1 s."""
    grid = select(setup, "cam1").text

    assert grid.count('<button class="cell pending"') == 1
    assert 'hx-trigger="every 1s"' in grid


def test_cells_react_on_press_and_hold_the_polls(setup):
    """A click is lost when the grid is replaced between press and release:
    cells react on press (keyboard: click with detail 0), and a poll cannot
    bring an older grid back over the answer of a click."""
    grid = setup.get("/matrix/grid").text

    assert grid.count('hx-trigger="pointerdown[buttons==1], click[!detail]"') == 4
    assert grid.count('hx-sync="#grid:replace"') == 4


def test_sources_are_rows_and_instance_outputs_are_columns(setup):
    page = setup.get("/matrix").text
    header = page[page.index("<thead>") : page.index("</thead>")]
    body = page[page.index("<tbody>") : page.index("</tbody>")]

    # Columns: one per instance output, headed by the instance id (hostname).
    assert header.count(">panelTest</span>") == 2
    assert "out 1" in header and "out 2" in header
    # Rows: one per source.
    assert body.count('<th class="source" scope="row">') == 3
    for source_id in ("cam1", "cam2", "cam3"):
        assert f'class="source-id">{source_id}<' in body
