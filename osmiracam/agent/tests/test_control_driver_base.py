"""Common driver base, through the fake camera (min_interval_s = 20 ms)."""

import asyncio

import pytest

from osmiracam_agent.control.actions import Axis, Speed
from osmiracam_agent.control.drivers.base import ControlParams
from osmiracam_agent.control.drivers.fake import FakeCamera

pytestmark = pytest.mark.anyio


async def settle(camera: FakeCamera, seconds: float = 0.15) -> None:
    """Let the sending task work for a while."""
    await asyncio.sleep(seconds)


@pytest.fixture
async def camera():
    driver = FakeCamera(ControlParams(driver="fake"))
    driver.start()
    yield driver
    await driver.close(timeout=0.5)


def test_speed_is_bounded():
    assert Speed(Axis.PAN, 3).value == 1.0
    assert Speed(Axis.PAN, -2.5).value == -1.0
    assert Speed(Axis.ZOOM, 0.25).value == 0.25


async def test_burst_sends_only_the_latest_value(camera):
    for i in range(1, 51):
        camera.set_speeds({Axis.PAN: i / 50})
        await asyncio.sleep(0.001)
    await settle(camera)

    sent = camera.commands("pan_tilt")
    assert sent[-1] == (1.0, 0.0)
    assert len(sent) < 25  # intermediate values were skipped, not queued


async def test_minimum_interval_between_commands(camera):
    for i in range(20):
        camera.set_speeds({Axis.PAN: (i % 2) - 0.5, Axis.ZOOM: i / 20})
        await asyncio.sleep(0.005)
    await settle(camera)

    times = [s.at for s in camera.sent]
    assert len(times) > 2
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert min(gaps) >= FakeCamera.min_interval_s * 0.9  # small timer tolerance


async def test_unchanged_value_is_not_sent_again(camera):
    camera.set_speeds({Axis.TILT: 0.5})
    await settle(camera)
    camera.set_speeds({Axis.TILT: 0.5})
    await settle(camera)

    assert camera.commands("pan_tilt") == [(0.0, 0.5)]


async def test_pan_and_tilt_travel_together(camera):
    camera.set_speeds({Axis.PAN: 0.3, Axis.TILT: -0.4})
    await settle(camera)

    assert camera.commands("pan_tilt") == [(0.3, -0.4)]


async def test_stop_goes_first(camera):
    camera.preset_recall(3)
    camera.set_speeds({Axis.ZOOM: 1.0})
    assert await camera.stop(timeout=1)

    first = camera.sent[0]
    assert first.command == "pan_tilt" and first.args == (0.0, 0.0)
    assert ("zoom", (0.0,)) in [(s.command, s.args) for s in camera.sent[:3]]
    await settle(camera)
    assert camera.commands("preset_recall") == [(3,)]  # still sent, after the stop
    assert camera.commands("zoom")[-1] == (0.0,)  # the stop cancelled the zoom


async def test_stop_is_retried_until_taken(camera):
    camera.fail = 3
    assert await camera.stop(timeout=1)

    assert camera.commands("pan_tilt") == [(0.0, 0.0)]
    assert camera.last_error is None  # the camera answered again


async def test_stop_times_out_when_the_camera_never_answers(camera):
    camera.fail = 10_000
    assert not await camera.stop(timeout=0.1)
    assert camera.last_error == "fake camera refused pan_tilt"
    camera.fail = 0  # let the fixture close it


async def test_one_shot_commands_keep_their_order(camera):
    camera.preset_store(1)
    camera.preset_recall(2)
    camera.autofocus(True)
    await settle(camera)

    assert [(s.command, s.args) for s in camera.sent] == [
        ("preset_store", (1,)),
        ("preset_recall", (2,)),
        ("autofocus", (True,)),
    ]


async def test_close_sends_a_stop():
    driver = FakeCamera(ControlParams(driver="fake"))
    driver.start()
    driver.set_speeds({Axis.PAN: 1.0})
    await settle(driver)

    await driver.close(timeout=1)

    assert driver.commands("pan_tilt")[-1] == (0.0, 0.0)
