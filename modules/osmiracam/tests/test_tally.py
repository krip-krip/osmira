"""Tally and UMD from the Core: player inputs, osmiracam-player.conf, light bar."""

import pytest
from conftest import (
    FakeSpawner,
    cam,
    conf_path,
    core_config,
    node_state,
    until,
)
from osmira_agent.core_client import CoreEvent
from test_instance import TWO_CAMS, FakeCore, FakePlayer, make_agent, ptz_cam
from test_pilot import DS4, PAD, SwitchCore, agent_with_pilot, control_config

from osmiracam.control.inputs import base

pytestmark = pytest.mark.anyio


def conf_lines(settings, source: int) -> list[str]:
    """The [camN] section of osmiracam-player.conf."""
    lines = conf_path(settings).read_text().splitlines()
    start = lines.index(f"[cam{source}]")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    return [line for line in lines[start + 1 : end] if line]


async def started(settings, player=None):
    core = FakeCore(core_config(TWO_CAMS))
    player = player or FakePlayer()
    agent = make_agent(settings, core, FakeSpawner(), player)
    await agent.refresh()
    return agent, player


async def test_tally_event_goes_to_the_source_input_and_the_conf(settings):
    agent, player = await started(settings)

    await agent.on_event(CoreEvent("tally", {"source_id": "cam2", "tally": "pgm"}))

    assert player.tallies == [(2, "pgm")]
    assert "tally = pgm" in conf_lines(settings, 2)
    assert "tally = off" in conf_lines(settings, 1)


async def test_umd_event_sets_the_label(settings):
    agent, player = await started(settings)

    await agent.on_event(CoreEvent("umd", {"source_id": "cam1", "text": "PLATEAU LARGE"}))

    assert player.labels[-1] == (1, "PLATEAU LARGE")
    assert "label = PLATEAU LARGE" in conf_lines(settings, 1)


async def test_state_event_sets_every_source_and_only_pushes_changes(settings):
    agent, player = await started(settings)
    sources = [
        {"source_id": "cam1", "tally": "off", "umd": "CAM1"},
        {"source_id": "cam2", "tally": "pvw", "umd": "WIDE"},
    ]
    state = {"config_version": "sha256:v1", "selections": [], "sources": sources}

    await agent.on_event(CoreEvent("state", node_state(state)))

    assert player.tallies == [(2, "pvw")]
    assert player.labels[-1] == (2, "WIDE")
    # After a reconnection, a state without the forced text: back to the label.
    player.tallies.clear()
    state["sources"] = [{"source_id": "cam2", "tally": "off", "umd": "CAM2"}]
    await agent.on_event(CoreEvent("state", node_state(state)))
    assert player.tallies == [(2, "off")]
    assert player.labels[-1] == (2, "CAM2")


async def test_state_from_an_older_core_leaves_tally_as_is(settings):
    agent, player = await started(settings)
    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "pgm"}))

    await agent.on_event(
        CoreEvent("state", node_state({"config_version": "sha256:v1", "selections": []}))
    )

    assert cam(agent).tally == {"cam1": "pgm"}


async def test_bad_events_and_unknown_sources_are_ignored(settings):
    agent, player = await started(settings)

    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "red"}))
    await agent.on_event(CoreEvent("umd", {"source_id": "cam1", "text": None}))
    await agent.on_event(CoreEvent("tally", {"source_id": "cam9", "tally": "pgm"}))

    assert player.tallies == []
    assert cam(agent).tally == {"cam9": "pgm"}  # kept: the source may come in a new config


async def test_tally_lost_while_player_restarts_is_put_right_by_the_status_check(settings):
    agent, player = await started(settings)
    player.down = True
    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "pgm"}))
    assert "tally = pgm" in conf_lines(settings, 1)  # a restarted player reads it

    player.down = False  # back, but it shows off (PLAYER_STATUS)
    await agent.status()

    assert player.tallies == [(1, "pgm")]


async def test_status_check_fixes_a_wrong_label_only_when_needed(settings):
    player = FakePlayer()
    status = dict(player.status)
    status["cameras"] = [ptz_cam(1, 50.0), {**ptz_cam(2, 50.0), "label": "OLD"}]
    player.status = status
    agent, player = await started(settings, player)
    player.labels.clear()

    await agent.status()

    assert player.labels == [(2, "CAM2")]
    assert player.tallies == []


async def test_long_umd_cut_by_player_is_not_pushed_again(settings):
    agent, player = await started(settings)
    text = "é" * 60  # 120 bytes: player keeps the first 95 (47 characters)
    await agent.on_event(CoreEvent("umd", {"source_id": "cam1", "text": text}))
    status = dict(player.status)
    status["cameras"] = [{**ptz_cam(1, 50.0), "label": "é" * 47}, ptz_cam(2, 50.0)]
    player.status = status
    player.labels.clear()

    await agent.status()

    assert player.labels == []


async def test_new_agent_without_the_core_starts_with_tally_off(settings):
    agent, _ = await started(settings)
    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "pgm"}))
    await agent.on_event(CoreEvent("umd", {"source_id": "cam1", "text": "WIDE"}))

    core = FakeCore(core_config(TWO_CAMS))
    core.down = True
    again = make_agent(settings, core, FakeSpawner())
    await again.start()  # from the local configuration

    assert "tally = off" in conf_lines(settings, 1)
    assert "label = CAM1" in conf_lines(settings, 1)


async def test_new_config_keeps_the_tally_in_the_conf(settings):
    agent, _ = await started(settings)
    await agent.on_event(CoreEvent("tally", {"source_id": "cam2", "tally": "pgm"}))

    config = core_config([*TWO_CAMS, ("cam3", 3, True)], version="sha256:v2")
    await cam(agent).apply(config)

    assert "tally = pgm" in conf_lines(settings, 2)


# --- light bar -------------------------------------------------------------------------


async def test_light_bar_follows_the_tally_of_the_driven_camera(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, player = agent_with_pilot(settings, core)
    await agent.refresh()  # drives cam1
    pilot._feedback._devices.add(PAD)  # gamepad connected, as DeviceAdded does

    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "pgm"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PGM)

    await agent.on_event(CoreEvent("tally", {"source_id": "cam1", "tally": "pvw"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PVW)

    await agent.on_event(CoreEvent("tally", {"source_id": "cam2", "tally": "pgm"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PVW)  # not the driven camera

    await cam(agent).select("cam2", 1)
    await until(lambda: pilot.target == "cam2")
    pilot.refresh_feedback()
    assert pad.indicators[-1] == (PAD, base.Indicator.PGM)

    await agent.on_event(CoreEvent("tally", {"source_id": "cam2", "tally": "off"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.READY)


async def test_warning_wins_over_the_tally(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, player = agent_with_pilot(settings, core)
    await agent.refresh()
    await agent.on_event(CoreEvent("tally", {"source_id": "cam3", "tally": "pgm"}))
    pad.send(base.DeviceAdded(PAD, DS4))
    pilot._feedback._devices.add(PAD)

    await cam(agent).select("cam3", 1)  # on PGM, but no control right here
    pilot.refresh_feedback()

    await until(lambda: pad.indicators[-1:] == [(PAD, base.Indicator.WARNING)])
