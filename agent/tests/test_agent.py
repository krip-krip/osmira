"""The generic agent with a fake Core and fake module adapters (no module
installed, no hardware)."""

import asyncio
import dataclasses
import json

import httpx2
import pytest
from conftest import node_config, until

from osmira_agent.adapter import Event
from osmira_agent.agent import Agent
from osmira_agent.core_client import CoreClient
from osmira_agent.store import NodeConfigStore
from osmira_agent.testing import FakeAdapter

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def fresh_fake_adapter():
    FakeAdapter.created.clear()
    FakeAdapter.fail_on = None
    yield
    FakeAdapter.fail_on = None


class FakeCore:
    """Serves a node configuration, records statuses and selections, can
    be down; tests feed the event stream through on_event()."""

    def __init__(self, config: dict | None) -> None:
        self.config = config
        self.down = False
        self.statuses: list[dict] = []
        self.selections: list[tuple[str, dict]] = []
        self.announces: list[dict] = []
        self.known = False  # the node is known once announced (ADR 0023)
        self.refuse_label = False  # answer 409: label used by another node

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down or self.config is None:
            raise httpx2.ConnectError("connection refused")
        path = request.url.path
        if path.endswith("/announce"):
            self.announces.append(json.loads(request.content))
            if self.refuse_label:
                return httpx2.Response(409, json={"detail": "label 'Pi' is already used"})
            created, self.known = not self.known, True
            return httpx2.Response(201 if created else 200, json={})
        if path.endswith("/config") and not self.known:
            return httpx2.Response(404, json={"detail": "node not found"})
        if path.endswith("/status"):
            self.statuses.append(json.loads(request.content))
            return httpx2.Response(204)
        if path.endswith("/selection"):
            self.selections.append((path, json.loads(request.content)))
            return httpx2.Response(200, json={})
        etag = f'"{self.config["version"]}"'
        if request.headers.get("if-none-match") == etag:
            return httpx2.Response(304)
        return httpx2.Response(200, json=self.config)


def make_agent(settings, core: FakeCore, adapters=None) -> Agent:
    http = httpx2.AsyncClient(
        base_url="http://core.test", transport=httpx2.MockTransport(core.handler)
    )
    return Agent(
        settings,
        CoreClient(http, "panelTest"),
        NodeConfigStore(settings.state_dir),
        # node_config() runs an "osmiracam" instance: FakeAdapter stands for it.
        adapters if adapters is not None else {"osmiracam": FakeAdapter},
        hardware={"model": "test"},
    )


ONE_CAM = [("cam1", 1, True)]


async def test_configuration_starts_the_instance(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))

    assert await agent.refresh() is True

    [adapter] = FakeAdapter.created
    assert adapter.started
    assert adapter.configs[0]["sources"][0]["id"] == "cam1"
    assert adapter.context.instance_id == "panelTest"
    assert adapter.context.state_dir == settings.state_dir / "panelTest"
    assert adapter.context.state_dir.is_dir()
    assert NodeConfigStore(settings.state_dir).load()["version"] == "sha256:v1"


async def test_the_node_announces_itself_before_asking_its_configuration(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(dataclasses.replace(settings, label="Pi régie"), core)

    assert await agent.refresh() is True
    await agent.refresh()

    [announce] = core.announces  # once per start
    assert announce["label"] == "Pi régie"
    assert announce["hardware"] == {"model": "test"}
    assert announce["hostname"]


async def test_a_refused_label_gets_no_configuration_and_is_tried_again(settings, caplog):
    core = FakeCore(node_config(ONE_CAM))
    core.refuse_label = True
    agent = make_agent(settings, core)

    assert await agent.refresh() is False
    assert await agent.refresh() is False

    assert not FakeAdapter.created
    assert len(core.announces) == 2
    assert caplog.text.count("set another label in agent.toml") == 1  # logged once
    core.refuse_label = False
    assert await agent.refresh() is True


async def test_a_node_deleted_in_the_core_announces_itself_again(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(settings, core)
    await agent.refresh()

    core.known = False  # deleted in the Core
    assert await agent.refresh() is False
    assert await agent.refresh() is False  # announced again, same version: nothing new

    assert len(core.announces) == 2
    assert core.known


async def test_adapter_gets_its_module_table(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)), {"osmiracam": FakeAdapter})
    agent._settings = agent._settings.__class__(
        **{**agent._settings.__dict__, "modules": {"osmiracam": {"answer": 42}}}
    )

    await agent.refresh()

    assert FakeAdapter.created[0].settings == {"answer": 42}


async def test_same_version_is_not_applied_again(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(settings, core)
    await agent.refresh()

    assert await agent.refresh() is False
    core.config = node_config(ONE_CAM + [("cam2", 2, True)], "sha256:v2")
    assert await agent.refresh() is True

    [adapter] = FakeAdapter.created  # the same adapter, given the new version
    assert len(adapter.configs) == 2


async def test_local_copy_is_used_when_the_core_is_down(settings):
    NodeConfigStore(settings.state_dir).save(node_config(ONE_CAM))
    agent = make_agent(settings, FakeCore(None))

    await agent.start()
    assert await agent.refresh() is False  # Core down: keeps the local copy

    assert FakeAdapter.created[0].started
    assert agent.version == "sha256:v1"


async def test_local_copy_of_another_node_is_ignored(settings):
    other = node_config(ONE_CAM)
    other["node"]["id"] = "other"
    NodeConfigStore(settings.state_dir).save(other)
    agent = make_agent(settings, FakeCore(None))

    await agent.start()

    assert FakeAdapter.created == []


async def test_module_without_adapter_is_reported_not_started(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)), adapters={})

    await agent.refresh()
    status = await agent.status()

    [summary] = status["instances"]
    assert summary["module"] == "osmiracam" and summary["state"] == "missing"
    assert "not installed" in summary["error"]


async def test_events_reach_the_instance(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    await agent.refresh()

    await agent.on_event(Event("tally", {"source_id": "cam1", "tally": "pgm"}))
    await agent.on_event(Event("select", {"output": 1, "source_id": "cam1"}))

    names = [e.name for e in FakeAdapter.created[0].events]
    assert names == ["tally", "select"]


async def test_event_naming_another_instance_is_not_delivered(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    await agent.refresh()

    await agent.on_event(Event("select", {"instance": "mv-1", "output": 1, "source_id": "cam1"}))

    assert FakeAdapter.created[0].events == []


async def test_config_changed_fetches_the_new_version(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(settings, core)
    await agent.refresh()
    core.config = node_config(ONE_CAM, "sha256:v2")

    await agent.on_event(Event("config_changed", {"version": "sha256:v2"}))

    assert agent.version == "sha256:v2"
    assert FakeAdapter.created[0].events == []  # handled by the agent


async def test_local_switch_waits_for_the_core_and_hides_its_choice(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(settings, core)
    await agent.refresh()
    adapter = FakeAdapter.created[0]

    core.down = True
    await adapter.context.send_selection(1, "cam1")  # the Core is unreachable: kept
    assert core.selections == []

    # Meanwhile the Core's own choice for output 1 does not reach the instance.
    await agent.on_event(Event("select", {"output": 1, "source_id": "cam9"}))
    state = {
        "config_version": "sha256:v1",
        "sources": [],
        "instances": {"panelTest": {"selections": [{"output": 1, "source_id": "cam9"}]}},
    }
    core.down = False
    await agent.on_event(Event("state", state))  # Core back: the switch is sent

    assert adapter.events[0].name == "state"
    assert adapter.events[0].data["selections"] == []
    assert core.selections == [
        ("/api/instances/panelTest/outputs/1/selection", {"source_id": "cam1"})
    ]
    await agent.on_event(Event("select", {"output": 1, "source_id": "cam9"}))
    assert adapter.events[-1].name == "select"  # nothing pending any more


async def test_status_merges_the_instance(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    await agent.refresh()
    FakeAdapter.created[0].extra_status = {"system": {"cma_free_mb": 70}, "player": {"x": 1}}

    status = await agent.status()

    assert status["config_version"] == "sha256:v1"
    [instance] = status["instances"]
    assert instance["status"] == {"fake_instance": "panelTest", "player": {"x": 1}}
    assert status["system"]["cma_free_mb"] == 70 and "uptime_s" in status["system"]
    assert status["catalog"]["fake"] is True
    assert status["catalog"]["adapters"] == {"osmiracam": "0"}
    assert status["instances"][0]["state"] == "running"


async def test_failing_instance_is_restarted_alone(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    await agent.refresh()
    first = FakeAdapter.created[0]

    FakeAdapter.fail_on = "handle_event"
    await agent.on_event(Event("tally", {"source_id": "cam1", "tally": "pgm"}))
    assert agent.instances["panelTest"].state == "failed"
    FakeAdapter.fail_on = None

    await until(lambda: agent.instances["panelTest"].state == "running")
    assert first.stopped  # left in a safe state first
    second = FakeAdapter.created[-1]
    assert second is not first and second.started
    assert second.configs[-1]["version"] == "sha256:v1"  # the last configuration


async def test_instance_failing_at_start_is_reported(settings):
    FakeAdapter.fail_on = "start"
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))

    await agent.refresh()
    status = await agent.status()

    assert status["instances"][0]["state"] == "failed"
    assert "start failed on purpose" in status["instances"][0]["error"]
    await agent.instances["panelTest"].stop()


async def test_run_stops_every_instance(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    stop = asyncio.Event()
    task = asyncio.create_task(agent.run(stop))
    await until(lambda: FakeAdapter.created and FakeAdapter.created[0].started)

    stop.set()
    await task

    assert FakeAdapter.created[0].stopped


async def test_state_is_split_per_instance(settings):
    agent = make_agent(settings, FakeCore(node_config(ONE_CAM)))
    await agent.refresh()
    state = {
        "config_version": "sha256:v1",
        "sources": [{"source_id": "cam1", "tally": "pgm", "umd": "CAM 1"}],
        "instances": {
            "panelTest": {"selections": [{"output": 1, "source_id": "cam1"}]},
            "mv-1": {"selections": [{"output": 1, "source_id": "cam9"}]},
        },
    }

    await agent.on_event(Event("state", state))

    [event] = FakeAdapter.created[0].events
    assert event.data == {
        "config_version": "sha256:v1",  # the instance's own version
        "selections": [{"output": 1, "source_id": "cam1"}],
        "sources": [{"source_id": "cam1", "tally": "pgm", "umd": "CAM 1"}],
    }


async def _report_until(agent: Agent, condition) -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(agent.report(stop))
    try:
        await until(condition)
    finally:
        stop.set()
        await task


async def test_status_file_tells_the_core_was_reached(settings):
    core = FakeCore(node_config(ONE_CAM))
    agent = make_agent(settings, core)
    await agent.refresh()
    path = settings.state_dir / "status.json"

    await _report_until(agent, lambda: path.exists() and core.statuses)

    written = json.loads(path.read_text())
    assert written["core_reached"] is True
    assert written["last_contact"] is not None
    assert written["status"]["config_version"] == "sha256:v1"


async def test_status_file_is_written_while_the_core_is_away(settings):
    core = FakeCore(node_config(ONE_CAM))
    core.down = True
    agent = make_agent(settings, core)
    await agent.refresh()  # not announced: the Core is down
    path = settings.state_dir / "status.json"

    await _report_until(agent, path.exists)

    written = json.loads(path.read_text())
    assert written["core_reached"] is False
    assert written["last_contact"] is None
    assert "metrics" in written["status"]
    assert core.statuses == []
