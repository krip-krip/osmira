"""An OsmiraCam instance run by the real agent, with a fake Core and a fake
player (httpx2 MockTransport), and a fake player process."""

import asyncio
import dataclasses
import json
from urllib.parse import parse_qsl

import httpx2
import pytest
from conftest import (
    STATION,
    FakeSpawner,
    adapter_with,
    cam,
    conf_path,
    core_config,
    instance_dir,
    instance_status,
    node_config,
    node_state,
    save_config,
    stored_version,
    until,
)
from osmira_agent.agent import Agent
from osmira_agent.core_client import CoreClient, CoreEvent
from osmira_agent.store import NodeConfigStore

from osmiracam.config import SelectionStore

pytestmark = pytest.mark.anyio

TWO_CAMS = [("cam1", 1, True), ("cam2", 2, True)]


def two_outputs(config: dict) -> dict:
    config["instance"]["outputs"] = 2
    return config


class FakeCore:
    """Serves a configuration that tests can change, an event stream tests can
    feed, or pretends to be down."""

    def __init__(self, config: dict | None) -> None:
        self.config = config
        self.down = False
        self.connections = 0
        self.statuses: list[dict] = []
        self.unknown_node = False
        self._stream: asyncio.Queue[bytes | None] | None = None

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down or self.config is None:
            raise httpx2.ConnectError("connection refused")
        if request.url.path.endswith("/announce"):
            return httpx2.Response(200, json={})  # a known node (ADR 0023)
        if request.url.path.endswith("/events"):
            return self._events()
        if request.url.path.endswith("/status"):
            if self.unknown_node:
                return httpx2.Response(404, json={"detail": "node 'panelTest' not found"})
            self.statuses.append(json.loads(request.content))
            return httpx2.Response(204)
        etag = f'"{self.config["version"]}"'
        if request.headers.get("if-none-match") == etag:
            return httpx2.Response(304, headers={"ETag": etag})
        return httpx2.Response(200, json=node_config(self.config), headers={"ETag": etag})

    def _events(self) -> httpx2.Response:
        self.connections += 1
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._stream = queue

        async def body():
            while (chunk := await queue.get()) is not None:
                yield chunk

        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, content=body())

    def push(self, name: str, data: dict) -> None:
        assert self._stream is not None, "no client connected"
        self._stream.put_nowait(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())

    def close_stream(self) -> None:
        assert self._stream is not None
        self._stream.put_nowait(None)


class FakePlayer:
    """player's local HTTP API: records switches, can be down (restarting)."""

    def __init__(self) -> None:
        self.selects: list[int] = []  # output 1
        self.output_selects: list[tuple[int, int]] = []  # (output, slot), outputs 2..
        self.inputs: list[tuple[int, str, int]] = []  # (slot, url, latency) set live
        self.labels: list[tuple[int, str]] = []
        self.tallies: list[tuple[int, str]] = []
        self.status = PLAYER_STATUS
        self.down = False
        self.old_version = False  # player without /input
        self.repointed: dict[int, int] = {}  # slot -> sources set live (each one connects)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("connection refused")
        path = request.url.path
        if path == "/status":
            return httpx2.Response(200, json=self._status())
        if path.startswith("/tally/"):
            _, _, slot_text, state = path.split("/")
            self.tallies.append((int(slot_text), state))
            return httpx2.Response(200, json={})
        slot = int(path.rsplit("/", 1)[1])
        form = dict(parse_qsl(request.content.decode(), keep_blank_values=True))
        if path.startswith("/input/"):
            if self.old_version:
                return httpx2.Response(404, json={"ok": False})
            self.inputs.append((slot, form["url"], int(form["latency_ms"])))
            self.repointed[slot] = self.repointed.get(slot, 0) + 1
        elif path.startswith("/label/"):
            self.labels.append((slot, form["text"]))
        elif path.startswith("/output/"):
            self.output_selects.append((int(path.split("/")[2]), slot))
        else:
            self.selects.append(slot)
        return httpx2.Response(200, json={})

    def _status(self) -> dict:
        """An input set live connects again at once: one more connection."""
        cameras = [
            {**c, "connects": c.get("connects", 0) + self.repointed.get(c.get("cam", 0), 0)}
            for c in self.status.get("cameras", [])
        ]
        return {**self.status, "cameras": cameras} if "cameras" in self.status else self.status


def ptz_cam(n: int, fps: float) -> dict:
    return {
        "cam": n,
        "label": f"CAM{n}",
        "tally": "off",
        "state": "streaming",
        "connected": True,
        "signal": True,
        "fps": fps,
        "mbps": 16.2,
        "width": 1920,
        "height": 1080,
        "connects": 1,
        "decode_errors": 3,
        "codec": "h264",
        "decoder": "h264_v4l2m2m",
        "last_error": "",
        "srt": {"rtt_ms": 1.2, "packets": 1000, "lost": 4, "retrans": 4, "dropped": 0},
    }


# player /status with cam2 on screen; inputs 3 and 4 are free; output 2 has
# no screen and keeps input 1.
PLAYER_STATUS = {
    "ok": True,
    "active": 2,
    "outputs": [
        {"output": 1, "connected": True, "screen": "HDMI-A-1 1920x1080@50", "active": 2},
        {"output": 2, "connected": False, "screen": None, "active": 1},
    ],
    "cameras": [ptz_cam(1, 49.9), ptz_cam(2, 50.0), ptz_cam(3, 0), ptz_cam(4, 0)],
    "system": {
        "mem_available_kb": 461728,
        "cma_total_kb": 524288,
        "cma_free_kb": 73412,
        "temp_c": 51.6,
    },
}


def make_agent(
    settings, core: FakeCore, spawner: FakeSpawner, player: FakePlayer | None = None, pilot=None
):
    """The agent of the node, running OsmiraCam with fakes."""
    core_http = httpx2.AsyncClient(
        base_url="http://core.test", transport=httpx2.MockTransport(core.handler)
    )
    player = player or FakePlayer()
    local_http = httpx2.AsyncClient(
        base_url="http://127.0.0.1:8081", transport=httpx2.MockTransport(player.handler)
    )
    return Agent(
        settings,
        CoreClient(core_http, STATION),
        NodeConfigStore(settings.state_dir),
        {"osmiracam": adapter_with(spawner, local_http, pilot)},
        hardware={"model": "Raspberry Pi 4 Model B Rev 1.5", "ram_mb": 905},
    )


def start_camera(settings) -> str:
    for line in conf_path(settings).read_text().splitlines():
        if line.startswith("start_camera"):
            return line.split("=")[1].strip()
    raise AssertionError("no start_camera")


# --- configuration (polling) ----------------------------------------------------


async def test_first_start_fetches_config_and_launches_player(settings):
    core = FakeCore(core_config([("cam1", 1, True)]))
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner)

    await agent.start()  # nothing stored yet: player not started
    assert spawner.processes == []

    assert await agent.refresh() is True
    await until(lambda: len(spawner.processes) == 1)
    assert "read:cam1" in conf_path(settings).read_text()
    assert stored_version(settings) == "sha256:v1"


async def test_unchanged_config_does_not_restart(settings):
    core = FakeCore(core_config([("cam1", 1, True)]))
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    assert await agent.refresh() is False
    await asyncio.sleep(0.05)
    assert len(spawner.processes) == 1


async def test_new_source_only_touches_its_input(settings):
    core = FakeCore(core_config([("cam1", 1, True)]))
    spawner, player = FakeSpawner(), FakePlayer()
    agent = make_agent(settings, core, spawner, player)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    core.config = core_config(TWO_CAMS, version="sha256:v2")
    assert await agent.refresh() is True

    await asyncio.sleep(0.05)
    assert len(spawner.processes) == 1  # no restart: the picture is not cut
    assert player.inputs == [(2, settings_url("cam2"), 20)]
    assert player.labels == [(2, "CAM2")]
    assert "read:cam2" in conf_path(settings).read_text()  # for the next start


def settings_url(source_id: str) -> str:
    return f"srt://192.168.104.253:8890?mode=caller&streamid=read:{source_id}:::instance=panelTest"


async def test_removed_source_only_touches_its_input(settings):
    four = [("cam1", 1, True), ("cam2", 2, True), ("cam3", 3, True), ("cam4", 4, True)]
    core = FakeCore(core_config(four))
    spawner, player = FakeSpawner(), FakePlayer()
    agent = make_agent(settings, core, spawner, player)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)
    # One output: cam1 shown, cam2 next, cam4 previous (ADR 0022); input 4 unused.
    assert cam(agent).assignment == ["cam1", "cam2", "cam4", None]

    core.config = core_config([c for c in four if c[0] != "cam2"], version="sha256:v2")
    await agent.refresh()

    assert player.inputs == [(2, settings_url("cam3"), 20)]  # the new next one
    assert cam(agent).assignment == ["cam1", "cam3", "cam4", None]
    assert len(spawner.processes) == 1


async def test_new_source_takes_the_free_input(settings):
    core = FakeCore(core_config([("cam1", 1, True), ("cam4", 4, True)]))
    agent = make_agent(settings, core, FakeSpawner(), FakePlayer())
    await agent.refresh()

    core.config = core_config(
        [("cam1", 1, True), ("cam5", 2, True), ("cam4", 4, True)], "sha256:v2"
    )
    await agent.refresh()

    assert cam(agent).assignment == ["cam1", "cam4", "cam5", None]


async def test_latency_change_only_reconnects_that_input(settings):
    core = FakeCore(core_config(TWO_CAMS))
    spawner, player = FakeSpawner(), FakePlayer()
    agent = make_agent(settings, core, spawner, player)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    data = core_config(TWO_CAMS, version="sha256:v2")
    data["sources"][1]["media"]["latency_ms"] = 40
    core.config = data
    await agent.refresh()

    await asyncio.sleep(0.05)
    assert len(spawner.processes) == 1  # no restart
    assert player.inputs == [(2, settings_url("cam2"), 40)]


async def test_old_player_without_input_route_is_restarted(settings):
    core = FakeCore(core_config([("cam1", 1, True)]))
    spawner, player = FakeSpawner(), FakePlayer()
    player.old_version = True
    agent = make_agent(settings, core, spawner, player)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    core.config = core_config(TWO_CAMS, version="sha256:v2")
    await agent.refresh()

    await until(lambda: len(spawner.processes) == 2)


async def test_inputs_survive_an_agent_restart(settings):
    core = FakeCore(core_config([("cam1", 1, True), ("cam4", 4, True)]))
    first = make_agent(settings, core, FakeSpawner(), FakePlayer())
    await first.refresh()
    core.config = core_config([("cam4", 4, True)], "sha256:v2")
    await first.refresh()

    second = make_agent(settings, FakeCore(None), FakeSpawner(), FakePlayer())
    await second.start()

    assert cam(second).assignment == [None, "cam4", None, None]


async def test_core_down_at_boot_uses_local_copies(settings):
    save_config(settings, core_config(TWO_CAMS))
    SelectionStore(instance_dir(settings)).save({1: "cam2"})
    spawner = FakeSpawner()
    agent = make_agent(settings, FakeCore(None), spawner)

    await agent.start()
    assert await agent.refresh() is False

    await until(lambda: len(spawner.processes) == 1)
    assert "read:cam1" in conf_path(settings).read_text()
    assert start_camera(settings) == "2"  # last source chosen by the Core


async def test_core_outage_keeps_player_running(settings):
    core = FakeCore(core_config([("cam1", 1, True)]))
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    core.down = True
    for _ in range(3):
        assert await agent.refresh() is False

    assert spawner.processes[0].returncode is None
    assert agent.version == "sha256:v1"


async def test_local_copy_of_another_node_is_ignored(settings):
    other = node_config(core_config([("cam1", 1, True)]))
    other["node"]["id"] = "otherNode"
    NodeConfigStore(settings.state_dir).save(other)
    spawner = FakeSpawner()
    agent = make_agent(settings, FakeCore(None), spawner)

    await agent.start()

    assert spawner.processes == []


# --- events from the Core -------------------------------------------------------


async def test_select_event_switches_player(settings):
    player = FakePlayer()
    agent = make_agent(settings, FakeCore(core_config(TWO_CAMS)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))

    await until(lambda: player.selects == [2])
    assert SelectionStore(instance_dir(settings)).load() == {1: "cam2"}


async def test_select_null_shows_first_viewable_source(settings):
    player = FakePlayer()
    config = core_config([("cam1", 1, False), ("cam2", 2, True)])
    agent = make_agent(settings, FakeCore(config), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": None}))

    await until(lambda: player.selects == [1])  # cam2, the only one decoded
    assert cam(agent).assignment[:1] == ["cam2"]


async def test_other_outputs_are_ignored(settings):
    player = FakePlayer()
    agent = make_agent(settings, FakeCore(core_config(TWO_CAMS)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 2, "source_id": "cam2"}))
    await asyncio.sleep(0.05)

    assert player.selects == []


async def test_each_output_shows_its_source(settings):
    player = FakePlayer()
    core = FakeCore(two_outputs(core_config(TWO_CAMS)))
    agent = make_agent(settings, core, FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 2, "source_id": "cam2"}))
    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam1"}))

    await until(lambda: player.output_selects == [(2, 2)] and player.selects == [1])
    assert SelectionStore(instance_dir(settings)).load() == {1: "cam1", 2: "cam2"}
    assert cam(agent).shown_slots == {1: 1, 2: 2}


async def test_state_event_selects_every_output(settings):
    player = FakePlayer()
    agent = make_agent(
        settings, FakeCore(two_outputs(core_config(TWO_CAMS))), FakeSpawner(), player
    )
    await agent.refresh()

    selections = [{"output": 1, "source_id": "cam2"}, {"output": 2, "source_id": "cam1"}]
    await agent.on_event(
        CoreEvent("state", node_state({"config_version": "sha256:v1", "selections": selections}))
    )

    await until(lambda: player.selects[-1:] == [2] and player.output_selects[-1:] == [(2, 1)])


async def test_each_output_starts_on_its_stored_source(settings):
    save_config(settings, two_outputs(core_config(TWO_CAMS)))
    SelectionStore(instance_dir(settings)).save({1: "cam2", 2: "cam1"})
    agent = make_agent(settings, FakeCore(None), FakeSpawner())

    await agent.start()

    text = conf_path(settings).read_text()
    assert "outputs = 2" in text
    assert "start_camera = 2\n" in text.split("[output2]")[0]
    assert "start_camera = 1\n" in text.split("[output2]")[1].split("[cam1]")[0]


async def test_more_outputs_restart_player(settings):
    core = FakeCore(core_config(TWO_CAMS))
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    core.config = two_outputs(core_config(TWO_CAMS, version="sha256:v2"))
    assert await agent.refresh() is True

    await until(lambda: len(spawner.processes) == 2)  # outputs are read at start only


async def test_select_waits_for_player_to_be_ready(settings):
    player = FakePlayer()
    player.down = True  # still starting
    agent = make_agent(settings, FakeCore(core_config(TWO_CAMS)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))
    await asyncio.sleep(0.1)
    player.down = False

    await until(lambda: player.selects == [2])


async def test_latest_select_wins(settings):
    player = FakePlayer()
    player.down = True
    agent = make_agent(settings, FakeCore(core_config(TWO_CAMS)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))
    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam1"}))
    player.down = False

    await until(lambda: player.selects == [1])
    await asyncio.sleep(0.6)  # the cancelled switch to cam2 never comes
    assert player.selects == [1]


async def test_new_config_keeps_the_selected_source(settings):
    core = FakeCore(core_config(TWO_CAMS))
    player = FakePlayer()
    agent = make_agent(settings, core, FakeSpawner(), player)
    await agent.refresh()
    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))

    core.config = core_config([("cam3", 1, True), *TWO_CAMS[:1], ("cam2", 3, True)], "sha256:v2")
    await agent.on_event(CoreEvent("config_changed", {"version": "sha256:v2"}))

    assert agent.version == "sha256:v2"
    assert cam(agent).assignment[:3] == ["cam1", "cam2", "cam3"]  # cam2 did not move
    assert start_camera(settings) == "2"
    await until(lambda: player.selects[-1:] == [2])


async def test_state_event_syncs_config_and_selection(settings):
    player = FakePlayer()
    core = FakeCore(core_config(TWO_CAMS, version="sha256:v2"))
    save_config(settings, core_config([("cam1", 1, True)]))  # older copy
    agent = make_agent(settings, core, FakeSpawner(), player)
    await agent.start()

    state = {"config_version": "sha256:v2", "selections": [{"output": 1, "source_id": "cam2"}]}
    await agent.on_event(CoreEvent("state", node_state(state)))

    assert agent.version == "sha256:v2"
    await until(lambda: player.selects[-1:] == [2])


async def test_full_run_with_event_stream(settings):
    """Real loops: the event stream drives player and reconnects after a break."""
    core = FakeCore(core_config(TWO_CAMS))
    player = FakePlayer()
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner, player)
    stop = asyncio.Event()
    task = asyncio.create_task(agent.run(stop))

    await until(lambda: core.connections == 1 and len(spawner.processes) == 1)
    core.push("select", {"output": 1, "source_id": "cam2"})
    await until(lambda: player.selects[-1:] == [2])

    core.close_stream()  # Core restarted, or network cut
    await until(lambda: core.connections == 2)
    core.push("select", {"output": 1, "source_id": "cam1"})
    await until(lambda: player.selects[-1:] == [1])

    stop.set()
    await asyncio.wait_for(task, 2)
    assert all(p.returncode is not None for p in spawner.processes)


# --- status report (heartbeat) ------------------------------------------------


async def test_status_before_any_configuration(settings):
    agent = make_agent(settings, FakeCore(None), FakeSpawner())

    status = await agent.status()

    assert status["config_version"] is None
    # No instance yet: no player block (the Core takes "not running").
    assert "player" not in status
    assert status["instances"] == []
    assert status["hardware"]["model"].startswith("Raspberry Pi 4")
    assert status["agent_version"] and status["hostname"]
    # The catalog goes with every status, so the Core always has the latest.
    assert "panasonic_aw" in [d["name"] for d in status["catalog"]["drivers"]]
    assert status["catalog"]["gamepads"][0]["id"] == "ds4"


async def test_status_maps_player_inputs_to_sources(settings):
    spawner = FakeSpawner()
    agent = make_agent(settings, FakeCore(core_config(TWO_CAMS)), spawner)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)

    status = await agent.status()

    assert status["config_version"] == "sha256:v1"
    assert instance_status(status)["player"]["running"] is True
    assert instance_status(status)["player"]["shown_source"] == "cam2"
    cams = instance_status(status)["player"]["sources"]
    assert [c["source_id"] for c in cams] == ["cam1", "cam2"]  # free inputs left out
    assert cams[0]["fps"] == 49.9 and cams[0]["width"] == 1920 and cams[0]["decode_errors"] == 3
    assert cams[0]["srt"]["lost"] == 4  # receiver-side SRT figures passed through
    assert cams[0]["codec"] == "h264" and cams[0]["decoder"] == "h264_v4l2m2m"
    assert status["system"]["cma_free_mb"] == 71
    assert status["system"]["temp_c"] == 51.6
    assert instance_status(status)["player"]["outputs"] == [
        {
            "output": 1,
            "connected": True,
            "screen": "HDMI-A-1 1920x1080@50",
            "selected_source": None,
            "shown_source": "cam2",
        },
        {
            "output": 2,
            "connected": False,
            "screen": None,
            "selected_source": None,
            "shown_source": "cam1",
        },
    ]


async def test_run_reports_status_regularly(settings):
    core = FakeCore(core_config(TWO_CAMS))
    agent = make_agent(settings, core, FakeSpawner())
    stop = asyncio.Event()
    task = asyncio.create_task(agent.run(stop))

    await until(lambda: len(core.statuses) >= 3)  # status_interval_s is short in tests
    stop.set()
    await asyncio.wait_for(task, 2)

    assert core.statuses[-1]["config_version"] == "sha256:v1"


async def test_status_goes_at_once_after_a_switch(settings):
    """The Core's matrix shows a switch as acknowledged (orange -> blue) only
    when the status arrives: it must not wait for the next heartbeat."""
    settings = dataclasses.replace(settings, status_interval_s=30)
    core = FakeCore(core_config(TWO_CAMS))
    spawner = FakeSpawner()
    agent = make_agent(settings, core, spawner)
    await agent.refresh()
    await until(lambda: len(spawner.processes) == 1)
    stop = asyncio.Event()
    task = asyncio.create_task(agent.report(stop))
    await until(lambda: len(core.statuses) == 1)  # the first heartbeat

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))

    await until(lambda: len(core.statuses) == 2)  # long before 30 s
    stop.set()
    await asyncio.wait_for(task, 2)


async def test_unknown_node_is_logged_once(settings, caplog):
    core = FakeCore(core_config(TWO_CAMS))
    agent = make_agent(settings, core, FakeSpawner())
    await agent.refresh()  # announced, then deleted in the Core
    core.unknown_node = True
    stop = asyncio.Event()

    task = asyncio.create_task(agent.report(stop))
    await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 2)

    refused = [r for r in caplog.records if "status not delivered" in r.message]
    assert len(refused) == 1
    assert "404" in refused[0].message
