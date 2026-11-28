"""Camera control in the agent: Pilot alone, then wired into the Agent
(fake Core, fake ptzview, fake gamepad, fake camera)."""

import asyncio
import json

import httpx2
import pytest
from conftest import FakeSpawner, core_config, until
from test_agent import FakeCore, FakePtzview

from osmiracam_agent.agent import Agent
from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import SelectCamera
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.fake import FakeCamera
from osmiracam_agent.control.inputs import base
from osmiracam_agent.control.inputs.fake import FakeInput
from osmiracam_agent.core_client import CoreClient, CoreEvent
from osmiracam_agent.pilot import Pilot
from osmiracam_agent.ptzview_client import PtzviewClient
from osmiracam_agent.station_config import ConfigStore, SelectionStore, StationConfig
from osmiracam_agent.supervisor import Supervisor

pytestmark = pytest.mark.anyio

PAD = "evdev:054c:05c4:90:fb:a6:b8:c3:00"
DS4 = base.DeviceInfo("Wireless Controller", 0x054C, 0x05C4, "gamepad")
STOP = (0.0, 0.0)


def control_config(controlled=("cam1", "cam2"), profile=None, output=1, version="sha256:v1"):
    """Three viewable cameras; `controlled` have a control block (fake driver)."""
    config = core_config([("cam1", 1, True), ("cam2", 2, True), ("cam3", 3, True)], version)
    for camera in config["cameras"]:
        if camera["id"] in controlled:
            camera["rights"]["control"] = True
            camera["control"] = {
                "driver": "fake",
                "host": camera["id"],
                "port": None,
                "username": None,
                "password": None,
                "options": {},
            }
        else:
            camera["control"] = None
    config["input"] = {"output": output, "profile": profile}
    return config


class Made:
    """create_driver that keeps the fake cameras it makes, by host (= camera id)."""

    def __init__(self) -> None:
        self.cameras: dict[str, list[FakeCamera]] = {}

    def __call__(self, params: ControlParams) -> FakeCamera:
        camera = drivers.create(params)
        self.cameras.setdefault(params.host, []).append(camera)
        return camera

    def last(self, camera_id: str) -> FakeCamera:
        return self.cameras[camera_id][-1]


# --- configuration --------------------------------------------------------------------


def test_config_reads_control_and_input():
    config = StationConfig.from_json(control_config(output=2, profile={"id": "p"}))

    assert config.cameras[0].control == ControlParams(driver="fake", host="cam1")
    assert config.cameras[2].control is None
    assert (config.input_output, config.input_profile) == (2, {"id": "p"})


def test_older_config_without_the_new_blocks():
    config = StationConfig.from_json(core_config([("cam1", 1, True)]))

    assert config.cameras[0].control is None
    assert (config.input_output, config.input_profile) == (1, None)


# --- Pilot ----------------------------------------------------------------------------


async def running_pilot(config=None, **kwargs):
    made, pad = Made(), FakeInput()
    pilot = Pilot(input_module=pad, create_driver=made, stop_timeout_s=0.5, **kwargs)
    await pilot.apply(StationConfig.from_json(config or control_config()))
    stop = asyncio.Event()
    task = asyncio.create_task(pilot.run(stop))
    return pilot, made, pad, stop, task


async def test_drives_the_camera_it_follows_and_stops_the_old_one():
    pilot, made, pad, stop, task = await running_pilot()
    await pilot.follow("cam1")
    pad.send(base.DeviceAdded(PAD, DS4), base.Axis(PAD, "ABS_X", 1.0))
    await until(lambda: (1.0, 0.0) in made.last("cam1").commands("pan_tilt"))

    await pilot.follow("cam2")
    await until(lambda: made.last("cam1").commands("pan_tilt")[-1] == STOP)
    assert pilot.target == "cam2"

    stop.set()
    await task
    assert made.last("cam2").commands("pan_tilt")[-1] == STOP  # stopped on the way out


async def test_camera_without_control_right_is_not_driven():
    pilot, made, pad, stop, task = await running_pilot()
    await pilot.follow("cam3")

    assert pilot.target is None
    pad.send(base.DeviceAdded(PAD, DS4))
    await until(lambda: (PAD, base.Indicator.WARNING) in pad.indicators)  # orange
    stop.set()
    await task


async def test_profile_from_the_core_and_invalid_profile():
    slow = {"id": "slow", "label": "Slow", "axes": {"ABS_X": {"action": "pan", "max_speed": 0.3,
            "deadzone": 0.0}}}  # fmt: skip
    pilot, made, pad, stop, task = await running_pilot(control_config(profile=slow))
    await pilot.follow("cam1")
    pad.send(base.DeviceAdded(PAD, DS4), base.Axis(PAD, "ABS_X", 1.0))
    await until(lambda: (0.3, 0.0) in made.last("cam1").commands("pan_tilt"))
    assert pilot.status()["devices"] == [{"source": PAD, "profile": "slow"}]

    bad = {"id": "bad", "axes": {"ABS_X": {"action": "roll"}}}
    await pilot.apply(StationConfig.from_json(control_config(profile=bad, version="v2")))
    assert pilot.status()["devices"] == [{"source": PAD, "profile": "ds4-default"}]
    stop.set()
    await task


async def test_gamepad_switch_goes_to_the_agent():
    pilot, made, pad, stop, task = await running_pilot()
    switches = []

    async def on_switch(action):
        switches.append(action)

    pilot.on_switch = on_switch
    pad.send(base.DeviceAdded(PAD, DS4), base.Axis(PAD, "ABS_HAT0X", 1.0))
    await until(lambda: switches == [SelectCamera("next")])
    stop.set()
    await task


# --- wired into the agent ---------------------------------------------------------------


class SwitchCore(FakeCore):
    """FakeCore that also takes the switches made on the station."""

    def __init__(self, config):
        super().__init__(config)
        self.selections: list[tuple[int, str]] = []
        self.refuse = False

    def handler(self, request):
        if request.method == "PUT" and "/outputs/" in request.url.path:
            if self.down:
                raise httpx2.ConnectError("connection refused")
            if self.refuse:
                return httpx2.Response(409, json={"detail": "not viewable"})
            output = int(request.url.path.split("/")[-2])
            self.selections.append((output, json.loads(request.content)["camera_id"]))
            return httpx2.Response(200, json={})
        return super().handler(request)


def agent_with_pilot(settings, core, ptzview=None):
    made, pad = Made(), FakeInput()
    pilot = Pilot(input_module=pad, create_driver=made, stop_timeout_s=0.5)
    core_http = httpx2.AsyncClient(
        base_url="http://core.test", transport=httpx2.MockTransport(core.handler)
    )
    ptzview = ptzview or FakePtzview()
    local_http = httpx2.AsyncClient(
        base_url="http://127.0.0.1:8081", transport=httpx2.MockTransport(ptzview.handler)
    )
    agent = Agent(
        settings,
        CoreClient(core_http, "panelTest"),
        ConfigStore(settings.state_dir),
        Supervisor(FakeSpawner(), restart_delay_s=0.01, stop_timeout_s=0.1),
        PtzviewClient(local_http),
        SelectionStore(settings.state_dir),
        hardware={},
        pilot=pilot,
    )
    return agent, pilot, made, pad, ptzview


async def test_agent_drives_the_shown_camera(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, _ = agent_with_pilot(settings, core)
    await agent.refresh()

    assert pilot.target == "cam1"  # nothing chosen by the Core: first viewable camera
    await agent.select("cam2", 1)
    assert pilot.target == "cam2"
    await agent.select("cam3", 1)  # shown, but no control right
    assert pilot.target is None


async def test_followed_output_only(settings):
    core = SwitchCore(control_config(output=2))
    core.config["station"]["outputs"] = 2
    agent, pilot, *_ = agent_with_pilot(settings, core)
    await agent.refresh()

    await agent.select("cam2", 1)
    assert pilot.target == "cam1"  # output 1 is not followed
    await agent.select("cam2", 2)
    assert pilot.target == "cam2"


async def test_gamepad_switch_shows_then_tells_the_core(settings):
    core = SwitchCore(control_config())
    ptzview = FakePtzview()
    agent, pilot, *_ = agent_with_pilot(settings, core, ptzview)
    await agent.refresh()

    await agent.gamepad_switch(SelectCamera("next"))
    assert agent.selected[1] == "cam2"
    assert pilot.target == "cam2"
    assert core.selections == [(1, "cam2")]

    await agent.gamepad_switch(SelectCamera("previous"))
    await agent.gamepad_switch(SelectCamera("previous"))  # wraps around
    assert agent.selected[1] == "cam3"
    await agent.gamepad_switch(SelectCamera("next"))
    assert agent.selected[1] == "cam1"
    await agent.gamepad_switch(SelectCamera(2))  # second viewable camera
    assert agent.selected[1] == "cam2"
    await until(lambda: ptzview.selects[-1:] == [2])  # input of cam2


async def test_switch_while_the_core_is_away_is_sent_when_it_is_back(settings):
    core = SwitchCore(control_config())
    agent, pilot, *_ = agent_with_pilot(settings, core)
    await agent.refresh()
    core.down = True

    await agent.gamepad_switch(SelectCamera("next"))
    assert agent.selected[1] == "cam2"  # switched locally all the same
    assert core.selections == []

    core.down = False
    # Reconnection: the Core still has its older choice; it must not win.
    await agent.on_event(CoreEvent("state", {"config_version": "sha256:v1",
                         "selections": [{"output": 1, "camera_id": "cam1"}]}))  # fmt: skip
    assert agent.selected[1] == "cam2"
    assert core.selections == [(1, "cam2")]

    await agent.on_event(CoreEvent("select", {"output": 1, "camera_id": "cam3"}))
    assert agent.selected[1] == "cam3"  # a newer choice of the Core applies again


async def test_switch_refused_by_the_core_is_dropped(settings):
    core = SwitchCore(control_config())
    core.refuse = True
    agent, *_ = agent_with_pilot(settings, core)
    await agent.refresh()

    await agent.gamepad_switch(SelectCamera("next"))
    await agent.on_event(CoreEvent("select", {"output": 1, "camera_id": "cam1"}))

    assert agent.selected[1] == "cam1"  # the Core's answer applies


async def test_agent_run_stops_the_cameras(settings):
    core = SwitchCore(control_config())
    agent, pilot, made, pad, _ = agent_with_pilot(settings, core)
    stop = asyncio.Event()
    task = asyncio.create_task(agent.run(stop))
    await until(lambda: pilot.target == "cam1")
    pad.send(base.DeviceAdded(PAD, DS4), base.Axis(PAD, "ABS_X", 1.0))
    await until(lambda: (1.0, 0.0) in made.last("cam1").commands("pan_tilt"))
    await until(lambda: any(s.get("control") for s in core.statuses))

    stop.set()
    await task
    assert made.last("cam1").commands("pan_tilt")[-1] == STOP
    control = [s["control"] for s in core.statuses if s.get("control")][-1]
    assert control["camera_id"] == "cam1"
