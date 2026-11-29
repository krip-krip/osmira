"""Tally and UMD from the Core: ptzview inputs, ptzview.conf, light bar."""

import pytest
from conftest import FakeSpawner, core_config, until
from test_agent import TWO_CAMS, FakeCore, FakePtzview, make_agent, ptz_cam
from test_pilot import DS4, PAD, SwitchCore, agent_with_pilot, control_config

from osmiracam_agent.control.inputs import base
from osmiracam_agent.core_client import CoreEvent

pytestmark = pytest.mark.anyio


def conf_lines(settings, camera: int) -> list[str]:
    """The [camN] section of ptzview.conf."""
    lines = settings.ptzview.conf_path.read_text().splitlines()
    start = lines.index(f"[cam{camera}]")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    return [line for line in lines[start + 1 : end] if line]


async def started(settings, ptzview=None):
    core = FakeCore(core_config(TWO_CAMS))
    ptzview = ptzview or FakePtzview()
    agent = make_agent(settings, core, FakeSpawner(), ptzview)
    await agent.refresh()
    return agent, ptzview


async def test_tally_event_goes_to_the_camera_input_and_the_conf(settings):
    agent, ptzview = await started(settings)

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam2", "tally": "pgm"}))

    assert ptzview.tallies == [(2, "pgm")]
    assert "tally = pgm" in conf_lines(settings, 2)
    assert "tally = off" in conf_lines(settings, 1)


async def test_umd_event_sets_the_label(settings):
    agent, ptzview = await started(settings)

    await agent.on_event(CoreEvent("umd", {"camera_id": "cam1", "text": "PLATEAU LARGE"}))

    assert ptzview.labels[-1] == (1, "PLATEAU LARGE")
    assert "label = PLATEAU LARGE" in conf_lines(settings, 1)


async def test_state_event_sets_every_camera_and_only_pushes_changes(settings):
    agent, ptzview = await started(settings)
    cameras = [
        {"camera_id": "cam1", "tally": "off", "umd": "CAM1"},
        {"camera_id": "cam2", "tally": "pvw", "umd": "WIDE"},
    ]
    state = {"config_version": "sha256:v1", "selections": [], "cameras": cameras}

    await agent.on_event(CoreEvent("state", state))

    assert ptzview.tallies == [(2, "pvw")]
    assert ptzview.labels[-1] == (2, "WIDE")
    # After a reconnection, a state without the forced text: back to the label.
    ptzview.tallies.clear()
    state["cameras"] = [{"camera_id": "cam2", "tally": "off", "umd": "CAM2"}]
    await agent.on_event(CoreEvent("state", state))
    assert ptzview.tallies == [(2, "off")]
    assert ptzview.labels[-1] == (2, "CAM2")


async def test_state_from_an_older_core_leaves_tally_as_is(settings):
    agent, ptzview = await started(settings)
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "pgm"}))

    await agent.on_event(CoreEvent("state", {"config_version": "sha256:v1", "selections": []}))

    assert agent.tally == {"cam1": "pgm"}


async def test_bad_events_and_unknown_cameras_are_ignored(settings):
    agent, ptzview = await started(settings)

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "red"}))
    await agent.on_event(CoreEvent("umd", {"camera_id": "cam1", "text": None}))
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam9", "tally": "pgm"}))

    assert ptzview.tallies == []
    assert agent.tally == {"cam9": "pgm"}  # kept: the camera may come in a new config


async def test_tally_lost_while_ptzview_restarts_is_put_right_by_the_status_check(settings):
    agent, ptzview = await started(settings)
    ptzview.down = True
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "pgm"}))
    assert "tally = pgm" in conf_lines(settings, 1)  # a restarted ptzview reads it

    ptzview.down = False  # back, but it shows off (PTZVIEW_STATUS)
    await agent.status()

    assert ptzview.tallies == [(1, "pgm")]


async def test_status_check_fixes_a_wrong_label_only_when_needed(settings):
    ptzview = FakePtzview()
    status = dict(ptzview.status)
    status["cameras"] = [ptz_cam(1, 50.0), {**ptz_cam(2, 50.0), "label": "OLD"}]
    ptzview.status = status
    agent, ptzview = await started(settings, ptzview)
    ptzview.labels.clear()

    await agent.status()

    assert ptzview.labels == [(2, "CAM2")]
    assert ptzview.tallies == []


async def test_long_umd_cut_by_ptzview_is_not_pushed_again(settings):
    agent, ptzview = await started(settings)
    text = "é" * 60  # 120 bytes: ptzview keeps the first 95 (47 characters)
    await agent.on_event(CoreEvent("umd", {"camera_id": "cam1", "text": text}))
    status = dict(ptzview.status)
    status["cameras"] = [{**ptz_cam(1, 50.0), "label": "é" * 47}, ptz_cam(2, 50.0)]
    ptzview.status = status
    ptzview.labels.clear()

    await agent.status()

    assert ptzview.labels == []


async def test_new_agent_without_the_core_starts_with_tally_off(settings):
    agent, _ = await started(settings)
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "pgm"}))
    await agent.on_event(CoreEvent("umd", {"camera_id": "cam1", "text": "WIDE"}))

    core = FakeCore(core_config(TWO_CAMS))
    core.down = True
    again = make_agent(settings, core, FakeSpawner())
    await again.start()  # from the local configuration

    assert "tally = off" in conf_lines(settings, 1)
    assert "label = CAM1" in conf_lines(settings, 1)


async def test_new_config_keeps_the_tally_in_the_conf(settings):
    agent, _ = await started(settings)
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam2", "tally": "pgm"}))

    config = core_config([*TWO_CAMS, ("cam3", 3, True)], version="sha256:v2")
    await agent._apply(config)

    assert "tally = pgm" in conf_lines(settings, 2)


# --- light bar -------------------------------------------------------------------------


async def test_light_bar_follows_the_tally_of_the_driven_camera(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, ptzview = agent_with_pilot(settings, core)
    await agent.refresh()  # drives cam1
    pilot._feedback._devices.add(PAD)  # gamepad connected, as DeviceAdded does

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "pgm"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PGM)

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam1", "tally": "pvw"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PVW)

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam2", "tally": "pgm"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.PVW)  # not the driven camera

    await agent.select("cam2", 1)
    pilot.refresh_feedback()
    assert pad.indicators[-1] == (PAD, base.Indicator.PGM)

    await agent.on_event(CoreEvent("tally", {"camera_id": "cam2", "tally": "off"}))
    assert pad.indicators[-1] == (PAD, base.Indicator.READY)


async def test_warning_wins_over_the_tally(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, ptzview = agent_with_pilot(settings, core)
    await agent.refresh()
    await agent.on_event(CoreEvent("tally", {"camera_id": "cam3", "tally": "pgm"}))
    pad.send(base.DeviceAdded(PAD, DS4))
    pilot._feedback._devices.add(PAD)

    await agent.select("cam3", 1)  # on PGM, but no control right here
    pilot.refresh_feedback()

    await until(lambda: pad.indicators[-1:] == [(PAD, base.Indicator.WARNING)])
