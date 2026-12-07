"""Decoding window (ADR 0022): many viewable sources, few player inputs."""

import asyncio
import dataclasses

import httpx2
import pytest
from conftest import MODULE_SETTINGS, FakeSpawner, cam, core_config, until
from osmira_agent.core_client import CoreEvent
from test_instance import PLAYER_STATUS, FakeCore, FakePlayer, make_agent, ptz_cam
from test_pilot import agent_with_pilot

from osmiracam import window
from osmiracam.config import InstanceConfig
from osmiracam.control.actions import SelectSource

pytestmark = pytest.mark.anyio

TEN = [(f"cam{n}", n, True) for n in range(1, 11)]


def config_of(sources, outputs: int = 1) -> InstanceConfig:
    data = core_config(sources)
    data["instance"]["outputs"] = outputs
    return InstanceConfig.from_json(data)


def url(source_id: str) -> str:
    return f"srt://192.168.104.253:8890?mode=caller&streamid=read:{source_id}:::instance=panelTest"


class SlowPlayer(FakePlayer):
    """An input pointed at a new source is not decoded until the test says so
    (`ready`), or fails at once (`fail`). Meanwhile it reports "connecting",
    or, with `stale`, what it said about its previous source (as the real
    player does until it reconnects): its state, error and codec."""

    def __init__(self) -> None:
        super().__init__()
        self.ready = {1, 2, 3, 4}
        self.fail = False
        self.stale: dict[str, object] | None = None

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/status" and not self.down:
            cams = []
            for n in range(1, 5):
                # One connection per source the input was pointed at, once decoded.
                connects = self.repointed.get(n, 0)
                entry = ptz_cam(n, 50.0) | {"connects": connects + 1, "codec": "hevc"}
                if n not in self.ready:
                    entry["connects"] = connects
                    if self.stale is not None:
                        entry |= self.stale
                    elif self.fail:
                        entry |= {"state": "waiting", "last_error": "connection refused"}
                    else:
                        entry |= {"state": "connecting", "signal": False}
                cams.append(entry)
            return httpx2.Response(200, json={**PLAYER_STATUS, "cameras": cams})
        response = super().handler(request)
        if path.startswith("/input/"):
            self.ready.discard(int(path.rsplit("/", 1)[1]))
        return response


def with_player(settings, **player):
    modules = {"osmiracam": {**MODULE_SETTINGS, "player": {**MODULE_SETTINGS["player"], **player}}}
    return dataclasses.replace(settings, modules=modules)


# --- pure functions ------------------------------------------------------------------


def test_neighbours_wrap_around():
    order = ["a", "b", "c", "d", "e"]

    assert window.neighbours(order, "a", 2) == ["b", "e"]
    assert window.neighbours(order, "c", 4) == ["d", "b", "e", "a"]
    assert window.neighbours(["a", "b"], "a", 2) == ["b"]


def test_window_of_the_gamepad_output_and_one_input_per_other_output():
    config = config_of(TEN, outputs=2)

    wanted = window.wanted(config, {1: "cam5", 2: "cam9"}, gamepad_output=1, window=3)

    assert wanted == ["cam5", "cam9", "cam6", "cam4"]
    assert window.capacity(slots=4, window=3, outputs=2) == 4
    assert window.capacity(slots=4, window=3, outputs=1) == 3  # 4th input unused


def test_only_one_h264_source_is_decoded():
    config = config_of(TEN)
    codecs = {"cam1": "h264", "cam2": "h264", "cam10": "h264"}

    assert window.wanted(config, {1: "cam1"}, 1, 3, codecs) == ["cam1"]
    assert window.wanted(config, {1: "cam5"}, 1, 3, {"cam6": "h264", "cam4": "h264"}) == [
        "cam5",
        "cam6",
    ]


def test_sources_keep_their_input():
    previous = ["cam1", "cam2", "cam10", None]

    moved = window.assign(["cam2", "cam3", "cam1"], previous, slots=4, used=3)

    assert moved == ["cam1", "cam2", "cam3", None]


def test_a_jump_never_loads_into_a_shown_input():
    assignment = ["cam1", "cam2", "cam10", None]

    assert window.load_slot(assignment, 3, keep={1}, target_window=["cam6", "cam7", "cam5"]) == 2
    assert window.load_slot(assignment, 3, keep={1}, target_window=["cam6", "cam2", "cam5"]) == 3


# --- instance ---------------------------------------------------------------------------


async def test_ten_sources_decode_a_window_of_three(settings):
    player = FakePlayer()
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)

    await agent.refresh()

    assert cam(agent).assignment == ["cam1", "cam2", "cam10", None]


async def test_next_is_instant_then_the_window_moves(settings):
    player = FakePlayer()
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))

    await until(lambda: player.selects == [2] and cam(agent).assignment[2] == "cam3")
    assert player.inputs == [(3, url("cam3"), 20)]  # only the input leaving the window
    assert cam(agent).assignment == ["cam1", "cam2", "cam3", None]


async def test_a_jump_keeps_the_picture_until_the_source_is_decoded(settings):
    player = SlowPlayer()
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))
    await until(lambda: (2, url("cam6"), 20) in player.inputs)
    await asyncio.sleep(0.1)
    assert player.selects == []  # cam1 stays on screen while cam6 loads

    player.ready.add(2)

    await until(lambda: player.selects == [2])
    await until(lambda: cam(agent).assignment == ["cam5", "cam6", "cam7", None])


async def test_an_unavailable_source_is_shown_anyway(settings):
    player = SlowPlayer()
    player.fail = True
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))

    await until(lambda: player.selects == [2], timeout=1.0)  # NO SIGNAL on cam6


async def test_a_jump_ignores_what_the_input_said_about_its_previous_source(settings):
    """Until the player reconnects an input, it still reports the previous
    source: streaming (with its codec) or its last error."""
    player = SlowPlayer()
    player.stale = {"state": "streaming", "signal": True, "codec": "h264"}
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))
    await until(lambda: (2, url("cam6"), 20) in player.inputs)
    await cam(agent).status()
    await asyncio.sleep(0.1)

    assert player.selects == []
    assert "cam6" not in cam(agent)._codecs  # the h264 was the previous source's
    player.ready.add(2)
    await until(lambda: player.selects == [2])
    await cam(agent).status()
    assert cam(agent)._codecs["cam6"] == "hevc"


async def test_an_error_left_by_the_previous_source_is_not_a_failure(settings):
    player = SlowPlayer()
    player.ready = {1, 3}
    player.stale = {"state": "waiting", "signal": False, "last_error": "connection refused"}
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()
    player.stale = {"state": "waiting", "signal": False, "last_error": "old error"}
    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))
    await until(lambda: (2, url("cam6"), 20) in player.inputs)

    # Input 2 still shows its previous error: not cam6's, no switch yet.
    await asyncio.sleep(0.2)
    assert player.selects == []
    # The same error for longer: cam6 fails too, NO SIGNAL.
    await until(lambda: player.selects == [2], timeout=2.0)


async def test_a_jump_between_two_h264_sources_cuts_at_once(settings):
    """ADR 0020: never two H.264 decodes, even while a jump loads."""
    sources = core_config(TEN)
    for source in sources["sources"]:
        if source["id"] in ("cam1", "cam6"):
            source["media"]["codec"] = "h264"
    player = SlowPlayer()
    agent = make_agent(settings, FakeCore(sources), FakeSpawner(), player)
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))

    # At once (input 2 is still "connecting"): NO SIGNAL until cam6 is decoded.
    await until(lambda: player.selects == [2])
    assert cam(agent).assignment == ["cam5", "cam6", "cam7", None]  # cam1 no longer decoded


async def test_the_status_goes_as_soon_as_a_new_neighbour_is_decoded(settings):
    """The Core's Routing grid shows it at once, not at the next heartbeat."""
    player = SlowPlayer()
    agent = make_agent(settings, FakeCore(core_config(TEN)), FakeSpawner(), player)
    await agent.refresh()
    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam2"}))
    await until(lambda: (3, url("cam3"), 20) in player.inputs)
    await asyncio.sleep(0.3)
    agent._report_now.clear()

    player.ready.add(3)  # cam3, the new neighbour, decodes

    await until(agent._report_now.is_set)


async def test_a_jump_gives_up_waiting_after_the_timeout(settings):
    player = SlowPlayer()
    agent = make_agent(
        with_player(settings, jump_timeout_s=0.2), FakeCore(core_config(TEN)), FakeSpawner(), player
    )
    await agent.refresh()

    await agent.on_event(CoreEvent("select", {"output": 1, "source_id": "cam6"}))
    await asyncio.sleep(0.1)
    assert player.selects == []

    await until(lambda: player.selects == [2], timeout=1.0)


async def test_second_output_takes_its_source_at_once(settings):
    player = SlowPlayer()
    config = core_config(TEN)
    config["instance"]["outputs"] = 2
    agent = make_agent(settings, FakeCore(config), FakeSpawner(), player)
    await agent.refresh()
    assert set(cam(agent).assignment) == {"cam1", "cam2", "cam10", None}

    await agent.on_event(CoreEvent("select", {"output": 2, "source_id": "cam5"}))

    await until(lambda: player.output_selects[-1:] == [(2, 4)])  # no wait: a fixed source
    assert (4, url("cam5"), 20) in player.inputs
    assert cam(agent).assignment[3] == "cam5"


async def test_two_fast_presses_go_two_steps(settings):
    from test_pilot import SwitchCore, control_config

    core = SwitchCore(control_config())
    player = SlowPlayer()
    agent, pilot, *_ = agent_with_pilot(settings, core, player)
    await agent.refresh()

    await cam(agent).gamepad_switch(SelectSource("next"))
    await cam(agent).gamepad_switch(SelectSource("next"))

    assert cam(agent).selected[1] == "cam3"
    await until(lambda: cam(agent).shown_source(1) == "cam3")
    assert pilot.target is None  # cam3 is shown, without the control right
