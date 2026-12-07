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
    return client.post("/routing/select", data=form)


def test_home_page_is_routing(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307 and response.headers["location"] == "/routing"
    assert ">Overview</a>" not in client.get("/routing").text  # no Overview page for now


def test_sidebar_follows_the_design_system_order(client):
    page = client.get("/routing").text
    items = ["Routing", "Sources", "Nodes", "Tally and UMD", "Drivers"]
    items += ["Metrics", "Core setup", "API"]

    positions = [page.index(f">{item}</a>") for item in items]

    assert positions == sorted(positions)
    assert 'href="/routing" aria-current="page">Routing</a>' in page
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
    page = client.get("/routing").text

    assert "/static/style.css?v=" in page and "/static/htmx.min.js?v=" in page
    assert client.get("/static/style.css?v=x").status_code == 200


def test_empty_matrix_explains_what_to_do(client):
    page = client.get("/routing").text

    assert "No source yet" in page and "/sources/new" in page
    assert "No instance output yet" in page and 'href="/nodes"' in page


def test_matrix_shows_sources_and_destinations(setup):
    page = setup.get("/routing").text

    for label in ("CAM 1", "CAM 2", "CAM 3", "Cadreur 1"):
        assert label in page
    assert page.count("Out 1") >= 1 and page.count("Out 2") >= 1
    # cam3: no view right -> disabled cells, no button for it
    assert '"source_id": "cam3"' not in page
    assert page.count('<span class="os-route os-route--forbidden" title') == 2  # 2 outputs


def test_click_selects_and_returns_the_grid(setup):
    response = select(setup, "cam2", output=2)

    assert response.status_code == 200
    assert 'id="grid"' in response.text
    assert "<html" not in response.text  # fragment only
    # No instance reports it yet: asked, not acknowledged.
    assert response.text.count('<button class="os-route os-route--pending"') == 1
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
    grid = setup.get("/routing/grid").text

    assert 'hx-trigger="every 1s"' in grid
    assert '<button class="os-route os-route--pending"' not in grid


def test_grid_is_polled_faster_while_an_online_instance_acknowledges(setup):
    """Orange cell of an online instance: reloaded every 300 ms, so the
    acknowledgement (about 0.2 s) shows without waiting for the next second."""
    status = node_status("panelTest", {"agent_version": "0.1.0"})
    assert setup.post("/api/nodes/panelTest/status", json=status).status_code == 204
    response = select(setup, "cam1")
    grid = setup.get("/routing/grid").text

    for fragment in (response.text, grid):
        assert 'hx-trigger="every 300ms"' in fragment
        assert fragment.count('<button class="os-route os-route--pending"') == 1


def test_offline_instance_does_not_speed_the_polling_up(setup):
    """Nobody can acknowledge: the orange cell stays, the grid stays at 1 s."""
    grid = select(setup, "cam1").text

    assert grid.count('<button class="os-route os-route--pending"') == 1
    assert 'hx-trigger="every 1s"' in grid


def test_cells_react_on_press_and_hold_the_polls(setup):
    """A click is lost when the grid is replaced between press and release:
    cells react on press (keyboard: click with detail 0), and a poll cannot
    bring an older grid back over the answer of a click."""
    grid = setup.get("/routing/grid").text

    assert grid.count('hx-trigger="pointerdown[buttons==1], click[!detail]"') == 4
    assert grid.count('hx-sync="#grid:replace"') == 4


def test_sources_are_rows_and_instance_outputs_are_columns(setup):
    page = setup.get("/routing").text
    header = page[page.index("<thead>") : page.index("</thead>")]
    body = page[page.index("<tbody>") : page.index("</tbody>")]

    # Columns: one per instance output, headed by the instance label (id on hover).
    assert header.count('title="panelTest">') == 2 and header.count("Cadreur 1</span>") == 2
    assert "Out 1" in header and "Out 2" in header
    # Rows: one per source.
    assert body.count('<th scope="row">') == 3
    for n in (1, 2, 3):
        assert f'class="os-routing__name" title="cam{n}">CAM {n}' in body


def test_matrix_url_leads_to_routing(client):
    response = client.get("/matrix", follow_redirects=False)

    assert response.status_code == 301 and response.headers["location"] == "/routing"


def test_grid_shows_the_tally_of_each_source(setup):
    setup.post("/api/tally", json={"source_id": "cam1", "tally": "pgm"})
    setup.post("/api/tally", json={"source_id": "cam2", "tally": "pvw"})

    grid = setup.get("/routing/grid").text
    cam1 = grid[grid.index('title="cam1">') : grid.index("</th>", grid.index('title="cam1">'))]
    cam2 = grid[grid.index('title="cam2">') : grid.index("</th>", grid.index('title="cam2">'))]
    cam3 = grid[grid.index('title="cam3">') : grid.index("</th>", grid.index('title="cam3">'))]

    assert "os-dot--program" in cam1 and "os-dot--preview" in cam2 and "os-dot" not in cam3
    assert "ON AIR" not in grid and "PVW" not in grid  # dots only, no text
