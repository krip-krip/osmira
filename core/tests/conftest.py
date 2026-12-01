from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from osmiracore.main import create_app
from osmiracore.settings import Settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """API client on a fresh, empty database for each test."""
    # No background SRT collection: tests drive the collector themselves.
    app = create_app(Settings(db_path=tmp_path / "test.db", srt_collector=False))
    # "with" runs the app's startup (database creation) and shutdown.
    with TestClient(app) as test_client:
        yield test_client


NODE_KEYS = {"agent_version", "hostname", "addresses", "hardware", "system", "metrics", "catalog"}


def add_node_instance(client: TestClient, data: dict, node_outputs: int = 2):
    """A node and an OsmiraCam instance on it, both with the same id (like a
    Pi running one camera operator position). `data`: id, label, and optionally max_decoders (node),
    outputs (instance)."""
    client.post(
        "/api/nodes",
        json={
            "id": data["id"],
            "label": data["label"],
            "max_decoders": data.get("max_decoders", 4),
            "outputs": max(node_outputs, data.get("outputs", 1)),
        },
    )
    instance = {k: v for k, v in data.items() if k != "max_decoders"}
    return client.post("/api/instances", json={**instance, "node_id": data["id"]})


def node_status(instance_id: str, flat: dict) -> dict:
    """A status in the old flat form (node and instance fields together) as
    the node status the agent sends: one instance, `instance_id`."""
    node = {k: v for k, v in flat.items() if k in NODE_KEYS}
    node["config_version"] = flat.get("node_config_version")
    instance = {k: v for k, v in flat.items() if k not in NODE_KEYS | {"node_config_version"}}
    node["instances"] = [
        {
            "id": instance_id,
            "module": "osmiracam",
            "state": "running",
            "config_version": instance.get("config_version"),
            "status": instance,
        }
    ]
    return node


def flat_status(instance_id: str = "panelTest", **flat: object):
    """NodeStatusIn from flat fields (agent_version, player=PlayerStatus(...),
    system, metrics...), with one instance `instance_id`."""
    from osmiracore.schemas import NodeStatusIn

    plain = {k: (v.model_dump() if hasattr(v, "model_dump") else v) for k, v in flat.items()}
    return NodeStatusIn.model_validate(node_status(instance_id, plain))


def instance_config(node_config: dict, instance_id: str | None = None) -> dict:
    """The configuration of one instance inside a node configuration (the
    first one if no id is given)."""
    items = node_config["instances"]
    item = items[0] if instance_id is None else next(i for i in items if i["id"] == instance_id)
    return item["config"]


def add_mediamtx(
    client: TestClient, instance_id: str, label: str, api_url: str, **settings: object
):
    """A MediaMTX server: an instance of module mediamtx read by the Core."""
    return client.post(
        "/api/instances",
        json={
            "id": instance_id,
            "label": label,
            "module": "mediamtx",
            "settings": {"api_url": api_url, **settings},
        },
    )


def put_mediamtx(
    client: TestClient,
    instance_id: str,
    label: str,
    api_url: str,
    enabled: bool = True,
    **settings: object,
):
    return client.put(
        f"/api/instances/{instance_id}",
        json={
            "label": label,
            "module": "mediamtx",
            "enabled": enabled,
            "settings": {"api_url": api_url, **settings},
        },
    )
