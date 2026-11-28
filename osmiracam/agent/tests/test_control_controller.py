"""Controller with fake cameras: merging, target, dead-man safety."""

import asyncio

import pytest

from osmiracam_agent.control.actions import (
    Axis,
    PresetRecall,
    SelectCamera,
    Speed,
    Stop,
)
from osmiracam_agent.control.controller import Controller
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.fake import FakeCamera

pytestmark = pytest.mark.anyio

FAKE = ControlParams(driver="fake")
STOP = (0.0, 0.0)


async def settle() -> None:
    await asyncio.sleep(0.15)


@pytest.fixture
async def controller():
    ctl = Controller(stop_timeout_s=0.5)
    await ctl.set_cameras({"cam1": FAKE, "cam2": ControlParams(driver="fake", host="2")})
    yield ctl
    await ctl.close()


def cam(ctl: Controller, camera_id: str) -> FakeCamera:
    driver = ctl.driver(camera_id)
    assert isinstance(driver, FakeCamera)
    return driver


async def test_actions_go_to_the_target(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 0.5))
    await controller.handle("pad", PresetRecall(4))
    await settle()

    assert cam(controller, "cam1").commands("pan_tilt") == [(0.5, 0.0)]
    assert cam(controller, "cam1").commands("preset_recall") == [(4,)]
    assert cam(controller, "cam2").sent == []


async def test_no_target_nothing_sent(controller):
    await controller.handle("pad", Speed(Axis.PAN, 0.5))
    await settle()

    assert cam(controller, "cam1").sent == [] and cam(controller, "cam2").sent == []


async def test_camera_without_control_right_is_not_a_target(controller):
    await controller.set_target("cam9")  # not in set_cameras: no "control" right

    assert controller.target is None


async def test_devices_merge_axis_by_axis(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 0.5))
    await controller.handle("keyboard", Speed(Axis.TILT, -0.3))
    await settle()

    assert cam(controller, "cam1").commands("pan_tilt")[-1] == (0.5, -0.3)


async def test_lost_device_stops_only_its_axes(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 0.5))
    await controller.handle("keyboard", Speed(Axis.TILT, -0.3))
    await settle()

    await controller.device_lost("pad")
    await settle()

    assert cam(controller, "cam1").commands("pan_tilt")[-1] == (0.0, -0.3)


async def test_lost_last_device_sends_a_full_stop(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.ZOOM, 1.0))
    await settle()

    await controller.device_lost("pad")
    await settle()

    camera = cam(controller, "cam1")
    assert camera.commands("pan_tilt")[-1] == STOP
    assert camera.commands("zoom")[-1] == (0.0,)


async def test_unknown_device_lost_changes_nothing(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 0.5))
    await settle()
    before = list(cam(controller, "cam1").sent)

    await controller.device_lost("midi")
    await settle()

    assert cam(controller, "cam1").sent == before


async def test_changing_target_stops_the_old_camera(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 1.0))
    await settle()

    await controller.set_target("cam2")
    await controller.handle("pad", Speed(Axis.TILT, 0.2))
    await settle()

    assert cam(controller, "cam1").commands("pan_tilt")[-1] == STOP
    assert cam(controller, "cam2").commands("pan_tilt") == [(0.0, 0.2)]  # pan not carried over


async def test_stop_action(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 1.0))
    await settle()
    await controller.handle("pad", Stop())
    await settle()

    assert cam(controller, "cam1").commands("pan_tilt")[-1] == STOP


async def test_removed_camera_is_stopped_and_closed(controller):
    await controller.set_target("cam1")
    await controller.handle("pad", Speed(Axis.PAN, 1.0))
    await settle()
    camera = cam(controller, "cam1")

    await controller.set_cameras({"cam2": ControlParams(driver="fake", host="2")})

    assert camera.commands("pan_tilt")[-1] == STOP
    assert controller.driver("cam1") is None
    assert controller.target is None


async def test_changed_control_params_recreate_the_driver(controller):
    old = cam(controller, "cam1")
    await controller.set_cameras(
        {
            "cam1": ControlParams(driver="fake", host="new"),
            "cam2": ControlParams(driver="fake", host="2"),
        }
    )

    assert controller.driver("cam1") is not old
    assert controller.driver("cam1").params.host == "new"


async def test_unknown_driver_is_skipped(controller):
    await controller.set_cameras({"cam1": FAKE, "cam3": ControlParams(driver="sony_visca")})

    assert controller.driver("cam3") is None
    assert controller.driver("cam1") is not None


async def test_start_and_close_stop_every_camera():
    ctl = Controller(stop_timeout_s=0.5)
    await ctl.set_cameras({"cam1": FAKE, "cam2": ControlParams(driver="fake", host="2")})
    cameras = [cam(ctl, "cam1"), cam(ctl, "cam2")]

    await ctl.start()
    assert all(c.commands("pan_tilt") == [STOP] for c in cameras)

    await ctl.set_target("cam1")
    await ctl.handle("pad", Speed(Axis.PAN, 1.0))
    await settle()
    await ctl.close()

    assert cameras[0].commands("pan_tilt")[-1] == STOP


async def test_a_move_during_the_start_up_stop_goes_after_it():
    ctl = Controller(stop_timeout_s=0.5)
    await ctl.set_cameras({"cam1": FAKE})
    await ctl.set_target("cam1")

    starting = asyncio.create_task(ctl.start())
    await asyncio.sleep(0)  # start() queued its stop
    await ctl.handle("pad", Speed(Axis.PAN, 1.0))  # the operator already moves
    await starting
    await settle()

    assert cam(ctl, "cam1").commands("pan_tilt") == [STOP, (1.0, 0.0)]  # not lost
    await ctl.close()


async def test_select_camera_is_passed_on():
    asked: list[SelectCamera] = []

    async def on_select(action: SelectCamera) -> None:
        asked.append(action)

    ctl = Controller(on_select=on_select)
    await ctl.handle("pad", SelectCamera("next"))

    assert asked == [SelectCamera("next")]


async def test_a_camera_controllable_after_start_is_stopped_first():
    ctl = Controller(stop_timeout_s=0.5)
    await ctl.start()
    await ctl.set_cameras({"cam1": FAKE})
    await settle()

    assert cam(ctl, "cam1").commands("pan_tilt") == [STOP]
    await ctl.close()
