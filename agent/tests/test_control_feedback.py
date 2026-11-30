"""Operator feedback: indicator and pulses, with the fake camera and fake input."""

import asyncio

import pytest

from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import Axis, PresetRecall, PresetStore, Speed
from osmiracam_agent.control.controller import Controller
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.feedback import Feedback
from osmiracam_agent.control.inputs.base import (
    DeviceAdded,
    DeviceInfo,
    DeviceLost,
    Indicator,
    Pulse,
)
from osmiracam_agent.control.inputs.fake import FakeInput

pytestmark = pytest.mark.anyio

PAD = "evdev:054c:05c4:90:fb:a6:b8:c3:00"
DS4 = DeviceInfo("Wireless Controller", 0x054C, 0x05C4, "gamepad")


async def bench(fail: int = 0, target: bool = True):
    controller = Controller(create_driver=drivers.create, stop_timeout_s=0.5)
    await controller.set_cameras({"cam": ControlParams("fake", options={"fail": fail})})
    if target:
        await controller.set_target("cam")
    pad = FakeInput()
    return controller, pad, Feedback(controller, pad, period_s=0.01)


async def test_ready_as_soon_as_the_gamepad_appears():
    controller, pad, feedback = await bench()
    await feedback.on_event(DeviceAdded(PAD, DS4))

    assert pad.indicators == [(PAD, Indicator.READY)]
    feedback.refresh()
    assert pad.indicators == [(PAD, Indicator.READY)]  # sent only when it changes
    await controller.close()


async def test_warning_without_a_camera_to_control():
    controller, pad, feedback = await bench(target=False)
    await feedback.on_event(DeviceAdded(PAD, DS4))

    assert pad.indicators == [(PAD, Indicator.WARNING)]
    await controller.close()


async def test_camera_error_warns_and_rumbles_once_then_ready_again():
    controller, pad, feedback = await bench(fail=3)  # 3 refused commands, then fine
    await feedback.on_event(DeviceAdded(PAD, DS4))
    refresher = asyncio.create_task(feedback.run())
    await controller.handle(PAD, Speed(Axis.PAN, 0.5))
    await asyncio.sleep(0.2)
    refresher.cancel()

    assert [i for _, i in pad.indicators] == [
        Indicator.READY,
        Indicator.WARNING,
        Indicator.READY,
    ]
    assert pad.pulses == [(PAD, Pulse.ERROR)]  # not at every retry
    await controller.close()


async def test_presets_rumble_on_the_gamepad_that_asked():
    controller, pad, feedback = await bench()
    other = "evdev:054c:09cc:aa:bb:cc:dd:ee:ff"
    await feedback.on_event(DeviceAdded(PAD, DS4))
    await feedback.on_event(DeviceAdded(other, DS4))
    await feedback.on_action(PAD, PresetRecall(1))
    await feedback.on_action(other, PresetStore(2))
    await feedback.on_action(PAD, Speed(Axis.PAN, 0.1))

    assert pad.pulses == [(PAD, Pulse.CONFIRM), (other, Pulse.STORED)]
    await controller.close()


async def test_lost_gamepad_gets_nothing_more():
    controller, pad, feedback = await bench()
    await feedback.on_event(DeviceAdded(PAD, DS4))
    await feedback.on_event(DeviceLost(PAD))
    await controller.set_target(None)
    feedback.refresh()

    assert pad.indicators == [(PAD, Indicator.READY)]
    await controller.close()


async def test_no_rumble_for_devices_that_do_not_want_it():
    controller, pad, _ = await bench(fail=3)
    feedback = Feedback(controller, pad, rumble=lambda source, pulse: source != PAD, period_s=0.01)
    await feedback.on_event(DeviceAdded(PAD, DS4))
    await feedback.on_action(PAD, PresetRecall(1))
    refresher = asyncio.create_task(feedback.run())
    await controller.handle(PAD, Speed(Axis.PAN, 0.5))
    await asyncio.sleep(0.2)
    refresher.cancel()

    assert pad.pulses == []
    assert (PAD, Indicator.WARNING) in pad.indicators  # the light bar still tells
    await controller.close()


async def test_rumble_chosen_per_event():
    controller, pad, _ = await bench()
    feedback = Feedback(
        controller, pad, rumble=lambda source, pulse: pulse == Pulse.STORED, period_s=0.01
    )
    await feedback.on_event(DeviceAdded(PAD, DS4))
    await feedback.on_action(PAD, PresetRecall(1))  # recall: not chosen
    await feedback.on_action(PAD, PresetStore(1))

    assert pad.pulses == [(PAD, Pulse.STORED)]
    await controller.close()
