import pytest
from conftest import add_node_instance, instance_config

INSTANCE = {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4, "outputs": 1}
CONFIG_URL = "/api/nodes/panelTest/config"


def source(n: int) -> dict:
    return {
        "id": f"cam{n}",
        "label": f"CAM {n}",
        "media": {"srt_url": f"srt://192.168.104.253:8890?mode=caller&streamid=read:cam{n}"},
        "control": {"driver": "panasonic_aw", "host": f"192.168.105.5{n}", "password": "secret"},
    }


@pytest.fixture
def setup(client):
    add_node_instance(client, INSTANCE)
    for n in range(1, 6):
        client.post("/api/sources", json=source(n))
    return client


def put_right(client, n: int, position: int, **levels):
    body = {"position": position, **levels}
    return client.put(f"/api/instances/panelTest/rights/cam{n}", json=body)


def test_config_lists_viewable_sources_by_position(setup):
    put_right(setup, 1, 2, decode=True, view=True)
    put_right(setup, 2, 1, decode=True, view=True)
    put_right(setup, 3, 3, decode=True)  # decode without view: not sent
    put_right(setup, 4, 4, control=True)  # control alone: not sent

    node_config = setup.get(CONFIG_URL).json()
    config = instance_config(node_config)

    assert node_config["node"] == {"id": "panelTest", "label": "Cadreur 1"}
    assert node_config["instances"][0]["module"] == "osmiracam"
    assert config["instance"] == {"id": "panelTest", "label": "Cadreur 1", "outputs": 1}
    assert [(c["id"], c["position"]) for c in config["sources"]] == [("cam2", 1), ("cam1", 2)]
    cam1 = config["sources"][1]
    assert cam1["rights"] == {"decode": True, "view": True, "control": False}
    assert cam1["media"]["srt_url"].endswith("read:cam1")


def test_control_block_only_with_the_control_right(setup):
    put_right(setup, 1, 1, decode=True, view=True, control=True)
    put_right(setup, 2, 2, decode=True, view=True)

    response = setup.get(CONFIG_URL)
    cam1, cam2 = instance_config(response.json())["sources"]

    assert cam1["control"] == {
        "driver": "panasonic_aw",
        "host": "192.168.105.51",
        "port": None,
        "username": None,
        "password": "secret",  # the instance drives the source itself (ADR 0004)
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

    assert instance_config(setup.get(CONFIG_URL).json())["sources"][0]["control"] is None


def test_input_block_defaults_to_the_built_in_profile(setup):
    assert instance_config(setup.get(CONFIG_URL).json())["input"] == {"output": 1, "profile": None}


def test_empty_config(setup):
    node_config = setup.get(CONFIG_URL).json()

    assert instance_config(node_config)["sources"] == []
    assert node_config["version"].startswith("sha256:")
    assert node_config["instances"][0]["version"].startswith("sha256:")


def test_unknown_instance_is_404(client):
    assert client.get("/api/nodes/nope/config").status_code == 404


def test_version_is_stable_without_changes(setup):
    put_right(setup, 1, 1, decode=True, view=True)

    first = setup.get(CONFIG_URL)
    second = setup.get(CONFIG_URL)

    assert first.json()["version"] == second.json()["version"]
    assert first.headers["ETag"] == f'"{first.json()["version"]}"'


def version(client) -> str:
    return client.get(CONFIG_URL).json()["version"]


def test_version_changes_with_rights(setup):
    put_right(setup, 1, 1, decode=True, view=True)
    before = version(setup)

    put_right(setup, 2, 2, decode=True, view=True)

    assert version(setup) != before


def test_version_changes_when_a_source_changes(setup):
    put_right(setup, 1, 1, decode=True, view=True)
    before = version(setup)

    body = source(1)
    del body["id"]
    body["media"]["latency_ms"] = 40
    setup.put("/api/sources/cam1", json=body)

    assert version(setup) != before


def test_unrelated_changes_keep_the_version(setup):
    put_right(setup, 1, 1, decode=True, view=True)
    before = version(setup)

    # cam5 is not on this instance; another instance gets rights.
    body = source(5)
    del body["id"]
    body["label"] = "OTHER"
    setup.put("/api/sources/cam5", json=body)
    add_node_instance(setup, {"id": "other", "label": "Other"})
    setup.put(
        "/api/instances/other/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )

    assert version(setup) == before


def test_if_none_match_returns_304(setup):
    put_right(setup, 1, 1, decode=True, view=True)
    etag = setup.get(CONFIG_URL).headers["ETag"]

    unchanged = setup.get(CONFIG_URL, headers={"If-None-Match": etag})
    put_right(setup, 2, 2, decode=True, view=True)
    changed = setup.get(CONFIG_URL, headers={"If-None-Match": etag})

    assert unchanged.status_code == 304
    assert unchanged.content == b""
    assert changed.status_code == 200


def test_no_global_source_limit(setup):
    # Only the node's own capacity limits decoding.
    setup.put("/api/nodes/panelTest", json={"label": "Big", "max_decoders": 40, "outputs": 2})
    for n in range(6, 31):
        setup.post("/api/sources", json=source(n))
    for n in range(1, 31):
        assert put_right(setup, n, n * 10, decode=True, view=True).status_code == 200

    assert len(instance_config(setup.get(CONFIG_URL).json())["sources"]) == 30


# --- several instances on a node (ADR 0019) -----------------------------------


def add_second_instance(client, **fields) -> None:
    body = {"id": "cam-op2", "label": "Cadreur 2", "node_id": "panelTest", **fields}
    assert client.post("/api/instances", json=body).status_code == 201


def test_node_config_lists_its_enabled_instances(setup):
    add_second_instance(setup)
    disabled = {"id": "cam-op3", "label": "Off", "node_id": "panelTest", "enabled": False}
    setup.put("/api/nodes/panelTest", json={"label": "Cadreur 1", "outputs": 3})
    setup.post("/api/instances", json=disabled)

    ids = [i["id"] for i in setup.get(CONFIG_URL).json()["instances"]]

    assert ids == ["panelTest", "cam-op2"]  # by label; cam-op3 is disabled


def test_each_instance_has_its_own_version(setup):
    add_second_instance(setup)
    before = {i["id"]: i["version"] for i in setup.get(CONFIG_URL).json()["instances"]}
    node_before = version(setup)

    setup.put(
        "/api/instances/cam-op2/rights/cam1", json={"position": 1, "decode": True, "view": True}
    )

    after = {i["id"]: i["version"] for i in setup.get(CONFIG_URL).json()["instances"]}
    assert after["panelTest"] == before["panelTest"]
    assert after["cam-op2"] != before["cam-op2"]
    assert version(setup) != node_before


def test_outputs_of_the_instances_fit_in_the_node(setup):
    # The node has 2 outputs (add_node_instance); panelTest uses 1.
    add_second_instance(setup)  # 1 more: full
    refused = setup.post(
        "/api/instances", json={"id": "cam-op3", "label": "C3", "node_id": "panelTest"}
    )
    assert refused.status_code == 409
    assert "outputs" in refused.json()["detail"]
    lowered = setup.put("/api/nodes/panelTest", json={"label": "P", "outputs": 1})
    assert lowered.status_code == 409


def test_viewable_sources_are_not_limited_by_decoders(setup):
    """ADR 0022: each instance decodes a window of its sources."""
    setup.put("/api/nodes/panelTest", json={"label": "P", "max_decoders": 2, "outputs": 1})
    for n in (1, 2, 3):
        assert put_right(setup, n, n, decode=True, view=True).status_code == 200

    config = instance_config(setup.get(CONFIG_URL).json())

    assert [c["id"] for c in config["sources"]] == ["cam1", "cam2", "cam3"]
