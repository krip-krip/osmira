"""Nodes announce themselves (ADR 0023): POST /api/nodes/{id}/announce."""

PI4 = {"model": "Raspberry Pi 4 Model B Rev 1.5", "arch": "aarch64"}


def announce(client, node_id: str = "node-p3n6tz", label: str = "Pi régie", **fields):
    body = {"label": label, "hostname": "paneltest", "hardware": PI4, **fields}
    return client.post(f"/api/nodes/{node_id}/announce", json=body)


def test_an_unknown_agent_becomes_a_node_with_its_model_capacities(client):
    response = announce(client)

    assert response.status_code == 201
    assert response.json() == {
        "id": "node-p3n6tz",
        "label": "Pi régie",
        "max_decoders": 4,
        "max_h264_decoders": 1,
        "outputs": 2,
    }
    assert client.get("/api/nodes/node-p3n6tz/config").status_code == 200


def test_an_unknown_model_gets_no_capacities(client):
    response = announce(client, hardware={"model": "x86_64"})

    assert response.status_code == 201
    body = response.json()
    assert (body["max_decoders"], body["max_h264_decoders"], body["outputs"]) == (0, 0, 0)


def test_a_known_node_follows_the_label_of_its_settings_and_keeps_its_capacities(client):
    announce(client)
    client.put("/api/nodes/node-p3n6tz", json={"max_decoders": 3, "outputs": 1})

    response = announce(client, label="Pi plateau")

    assert response.status_code == 200
    assert response.json()["label"] == "Pi plateau"
    assert response.json()["max_decoders"] == 3  # edited in the Core, kept


def test_saving_capacities_keeps_the_label(client):
    announce(client)

    client.post("/nodes/node-p3n6tz", data={"max_decoders": "2", "outputs": "2"})

    node = client.get("/api/nodes/node-p3n6tz").json()
    assert (node["label"], node["max_decoders"]) == ("Pi régie", 2)


def test_a_label_used_by_another_node_is_refused_and_shown(client):
    announce(client)

    refused = announce(client, node_id="node-x7k9m2", label=" pi RÉGIE")

    assert refused.status_code == 409
    assert client.get("/api/nodes/node-x7k9m2").status_code == 404
    page = client.get("/nodes").text
    assert "Agent refused" in page and "paneltest" in page

    accepted = announce(client, node_id="node-x7k9m2", label="Pi 2")

    assert accepted.status_code == 201
    assert "Agent refused" not in client.get("/nodes").text


def test_the_node_page_shows_the_id_read_only_with_copy(client):
    announce(client)

    page = client.get("/nodes/node-p3n6tz").text

    assert 'value="node-p3n6tz" readonly' in page and 'data-copy="node-id"' in page
    assert 'name="label"' not in page  # set in the agent's settings


def test_an_invalid_node_id_is_refused(client):
    assert announce(client, node_id="bad id!").status_code in (404, 422)
