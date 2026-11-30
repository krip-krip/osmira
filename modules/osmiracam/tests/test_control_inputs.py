"""evdev input module with fake devices imitating a DualShock 4 (no hardware)."""

import asyncio
import os
from dataclasses import dataclass, field

import pytest
from evdev import InputEvent, ecodes

from osmiracam_agent.control import controllers, inputs
from osmiracam_agent.control.inputs import linux_evdev
from osmiracam_agent.control.inputs.base import (
    Axis,
    Button,
    DeviceAdded,
    DeviceLost,
    Indicator,
    Pulse,
)
from osmiracam_agent.control.inputs.fake import FakeInput
from osmiracam_agent.control.inputs.linux_evdev import (
    EvdevInput,
    classify,
    code_name,
    find_leds,
    normalise,
    source_id,
)

pytestmark = pytest.mark.anyio

STICKS = [ecodes.ABS_X, ecodes.ABS_Y, ecodes.ABS_RX, ecodes.ABS_RY, ecodes.ABS_Z, ecodes.ABS_RZ]
HATS = [ecodes.ABS_HAT0X, ecodes.ABS_HAT0Y]
DS4_BUTTONS = [ecodes.BTN_SOUTH, ecodes.BTN_EAST, ecodes.BTN_NORTH, ecodes.BTN_WEST, ecodes.BTN_TL]


@dataclass
class Ids:
    vendor: int = 0x054C
    product: int = 0x09CC


@dataclass
class Range:
    min: int
    max: int


@dataclass
class FakeDevice:
    path: str = "/dev/input/event20"
    name: str = "Sony Interactive Entertainment Wireless Controller"
    phys: str = "usb-0000:01:00.0-1.3/input3"
    uniq: str = ""
    info: Ids = field(default_factory=Ids)
    keys: list[int] = field(default_factory=lambda: list(DS4_BUTTONS))
    axes: dict[int, Range] = field(
        default_factory=lambda: {
            **{a: Range(0, 255) for a in STICKS},
            **{h: Range(-1, 1) for h in HATS},
        }
    )
    props: list[int] = field(default_factory=list)
    closed: bool = False
    grabbed: bool = False

    def __post_init__(self) -> None:
        self.queue: asyncio.Queue[InputEvent | None] = asyncio.Queue()

    def capabilities(self, verbose: bool = False, absinfo: bool = True) -> dict[int, list[int]]:
        caps = {ecodes.EV_KEY: self.keys}
        if self.axes:
            caps[ecodes.EV_ABS] = list(self.axes)
        return caps

    def input_props(self) -> list[int]:
        return self.props

    def absinfo(self, axis_num: int) -> Range:
        return self.axes[axis_num]

    async def async_read_loop(self):
        while True:
            event = await self.queue.get()
            if event is None:
                raise OSError(19, "No such device")  # unplugged
            yield event

    def grab(self) -> None:
        self.grabbed = True

    rumbles: list = field(default_factory=list)  # (strong, weak, length_ms) played
    erased: int = 0
    no_rumble: bool = False

    def upload_effect(self, effect) -> int:
        if self.no_rumble:
            raise OSError(38, "Function not implemented")
        rumble = effect.u.ff_rumble_effect
        self.rumbles.append(
            (rumble.strong_magnitude, rumble.weak_magnitude, effect.ff_replay.length)
        )
        return len(self.rumbles)

    def write(self, etype: int, code: int, value: int) -> None:
        assert etype == ecodes.EV_FF and value == 1

    def erase_effect(self, ff_id: int) -> None:
        self.erased += 1

    def close(self) -> None:
        self.closed = True

    # test helpers
    def press(self, code: int, value: int = 1) -> None:
        self.queue.put_nowait(InputEvent(0, 0, ecodes.EV_KEY, code, value))

    def move(self, code: int, value: int) -> None:
        self.queue.put_nowait(InputEvent(0, 0, ecodes.EV_ABS, code, value))

    def unplug(self) -> None:
        self.queue.put_nowait(None)


def motion_sensors() -> FakeDevice:
    return FakeDevice(
        path="/dev/input/event21",
        name="Sony Interactive Entertainment Wireless Controller Motion Sensors",
        keys=[],
        props=[ecodes.INPUT_PROP_ACCELEROMETER],
    )


def touchpad() -> FakeDevice:
    return FakeDevice(
        path="/dev/input/event22",
        name="Sony Interactive Entertainment Wireless Controller Touchpad",
        keys=[ecodes.BTN_LEFT, ecodes.BTN_TOUCH],
        props=[ecodes.INPUT_PROP_POINTER, ecodes.INPUT_PROP_BUTTONPAD],
    )


def keyboard() -> FakeDevice:
    return FakeDevice(path="/dev/input/event0", name="AT keyboard", keys=[ecodes.KEY_A], axes={})


def mouse() -> FakeDevice:
    return FakeDevice(path="/dev/input/event7", name="Mouse", keys=[ecodes.BTN_MOUSE], axes={})


# --- pure functions ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "low", "high", "expected"),
    [
        (0, 0, 255, -1.0),
        (255, 0, 255, 1.0),
        (127.5, 0, 255, 0.0),
        (191, 0, 255, 0.498),
        (-32768, -32768, 32767, -1.0),
        (32767, -32768, 32767, 1.0),
        (-1, -1, 1, -1.0),
        (0, -1, 1, 0.0),
        (1, -1, 1, 1.0),
        (300, 0, 255, 1.0),  # out of range: bounded
        (5, 5, 5, 0.0),  # empty range
    ],
)
def test_normalise(value, low, high, expected):
    assert normalise(value, low, high) == pytest.approx(expected, abs=0.002)


def test_code_names():
    assert code_name(ecodes.EV_KEY, ecodes.BTN_SOUTH) == "BTN_SOUTH"  # not BTN_A / BTN_GAMEPAD
    assert code_name(ecodes.EV_KEY, ecodes.BTN_NORTH) == "BTN_NORTH"
    assert code_name(ecodes.EV_KEY, ecodes.BTN_TL) == "BTN_TL"
    assert code_name(ecodes.EV_ABS, ecodes.ABS_RX) == "ABS_RX"


@pytest.mark.parametrize(
    ("device", "kind", "reason"),
    [
        (FakeDevice(keys=[ecodes.BTN_GAMEPAD]), "gamepad", "gamepad"),
        (motion_sensors(), None, "motion sensors"),
        (touchpad(), None, "touchpad"),
        (keyboard(), None, "keyboard (not supported yet)"),
        (mouse(), None, "mouse"),
        (FakeDevice(keys=[ecodes.BTN_GAMEPAD], axes={}), None, "not a gamepad"),
    ],
)
def test_classify(device, kind, reason):
    verdict = classify(device)
    assert (verdict.kind, verdict.reason) == (kind, reason)


# --- the module ---------------------------------------------------------------------


class Bench:
    """EvdevInput over a set of fake devices that can be plugged and unplugged."""

    def __init__(self, *devices: FakeDevice, sysfs: str = "/nonexistent") -> None:
        self.devices = {d.path: d for d in devices}
        self.events: list = []
        self.module = EvdevInput(
            scan_interval_s=0.01,
            list_devices=lambda: list(self.devices),
            open_device=lambda path: self.devices[path],
            sysfs_input_dir=sysfs,
        )

    async def emit(self, event) -> None:
        self.events.append(event)

    async def __aenter__(self) -> "Bench":
        self.task = asyncio.create_task(self.module.run(self.emit))
        await settle()
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass


async def settle() -> None:
    await asyncio.sleep(0.05)


def gamepad() -> FakeDevice:
    pad = FakeDevice()
    pad.keys.append(ecodes.BTN_GAMEPAD)
    return pad


SOURCE = "evdev:054c:09cc:usb-0000:01:00.0-1.3/input3"


async def test_ds4_is_announced_and_others_ignored():
    pad, sensors, pad_touch = gamepad(), motion_sensors(), touchpad()
    async with Bench(pad, sensors, pad_touch, keyboard()) as bench:
        added = [e for e in bench.events if isinstance(e, DeviceAdded)]

    assert len(added) == 1
    assert added[0].source == SOURCE
    assert added[0].info.usb_id == "054c:09cc"
    assert added[0].info.kind == "gamepad"
    assert sensors.closed and pad_touch.closed  # ignored devices are not kept open


async def test_events_are_normalised():
    pad = gamepad()
    async with Bench(pad) as bench:
        pad.move(ecodes.ABS_X, 255)
        pad.move(ecodes.ABS_RY, 0)
        pad.move(ecodes.ABS_HAT0X, -1)
        pad.press(ecodes.BTN_SOUTH, 1)
        pad.press(ecodes.BTN_SOUTH, 2)  # key repeat: dropped
        pad.press(ecodes.BTN_SOUTH, 0)
        await settle()
        events = list(bench.events)

    assert events[1:] == [
        Axis(SOURCE, "ABS_X", 1.0),
        Axis(SOURCE, "ABS_RY", -1.0),
        Axis(SOURCE, "ABS_HAT0X", -1.0),
        Button(SOURCE, "BTN_SOUTH", True),
        Button(SOURCE, "BTN_SOUTH", False),
    ]


async def test_unplugged_then_plugged_again():
    pad = gamepad()
    async with Bench(pad) as bench:
        pad.unplug()
        del bench.devices[pad.path]
        await settle()
        assert bench.events[-1] == DeviceLost(bench.events[0].source, closed=False)
        assert pad.closed

        again = gamepad()
        bench.devices[again.path] = again
        await settle()
        events = list(bench.events)

    assert [type(e) for e in events] == [DeviceAdded, DeviceLost, DeviceAdded]


async def test_stopping_the_module_reports_the_device_lost():
    pad = gamepad()
    async with Bench(pad) as bench:
        pass

    assert bench.events[-1] == DeviceLost(bench.events[0].source, closed=True)


async def test_grab_is_off_by_default():
    pad = gamepad()
    async with Bench(pad):
        pass
    assert not pad.grabbed


# --- registry and models --------------------------------------------------------------


def test_registry():
    assert [i["name"] for i in inputs.catalog()] == ["evdev", "fake"]
    assert inputs.input_class("fake") is FakeInput
    with pytest.raises(inputs.UnknownInput):
        inputs.input_class("midi")


def test_ds4_model():
    model = controllers.model_for("054c:05c4")
    assert model is not None and model.id == "ds4"
    assert controllers.model_for("054c:09cc") is model
    assert controllers.model_for("045e:028e") is None  # Xbox 360: no model yet

    codes = [c.code for c in model.controls]
    ids = [c.id for c in model.controls]
    assert len(set(codes)) == len(codes) and len(set(ids)) == len(ids)
    assert model.control("BTN_SOUTH").label == "Cross ✕"
    kinds = {c.kind for c in model.controls}
    assert kinds == {"stick", "trigger", "button", "dpad"}


def test_ds4_codes_exist_in_evdev():
    model = controllers.model_for("054c:09cc")
    for control in model.controls:
        assert control.code in ecodes.ecodes, control.code


async def test_fake_input_module():
    fake = FakeInput()
    received = []

    async def emit(event):
        received.append(event)

    task = asyncio.create_task(fake.run(emit))
    fake.send(DeviceLost("x"))
    await asyncio.sleep(0.01)
    task.cancel()

    assert received == [DeviceLost("x")]


def test_source_id_prefers_the_unique_number(tmp_path):
    # A DualShock 4 has no phys but gives its Bluetooth address, also over USB.
    pad = FakeDevice(phys="", uniq="90:fb:a6:b8:c3:00")
    assert source_id(pad, str(tmp_path)) == "evdev:054c:09cc:90:fb:a6:b8:c3:00"


def test_source_id_falls_back_to_the_usb_port_then_the_path(tmp_path):
    event = tmp_path / "event4"
    event.touch()
    by_path = tmp_path / "by-path"
    by_path.mkdir()
    (by_path / "platform-pci-0000:01:00.0-usb-0:1.4:1.0-joystick").symlink_to(tmp_path / "js0")
    (by_path / "platform-pci-0000:01:00.0-usb-0:1.4:1.0-event-joystick").symlink_to(event)

    assert source_id(FakeDevice(phys="usb-1.3/input3"), str(by_path)).endswith(":usb-1.3/input3")
    no_phys = FakeDevice(path=str(event), phys="")
    assert source_id(no_phys, str(by_path)).endswith(
        ":platform-pci-0000:01:00.0-usb-0:1.4:1.0-event-joystick"
    )
    assert source_id(no_phys, str(tmp_path / "missing")).endswith(f":{event}")


# --- feedback: light bar and rumble ---------------------------------------------------


def light_bar(tmp_path, event="event20"):
    """Fake sysfs of a DualShock 4: <sysfs>/<event>/device/device/leds/input13:<colour>."""
    leds = tmp_path / event / "device" / "device" / "leds"
    for name in ("input13:red", "input13:green", "input13:blue", "input13:global"):
        (leds / name).mkdir(parents=True)
        (leds / name / "brightness").write_text("0")
    return tmp_path


def colour(sysfs, event="event20"):
    leds = sysfs / event / "device" / "device" / "leds"
    return tuple(
        int((leds / f"input13:{c}" / "brightness").read_text()) for c in ("red", "green", "blue")
    )


def test_find_leds(tmp_path):
    sysfs = light_bar(tmp_path)

    assert set(find_leds("/dev/input/event20", str(sysfs))) == {"red", "green", "blue"}
    assert find_leds("/dev/input/event21", str(sysfs)) == {}  # no light bar


async def test_light_bar_colours(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_evdev, "BLINK_HALF_PERIOD_S", 0.05)
    sysfs = light_bar(tmp_path)
    pad = gamepad()
    async with Bench(pad, sysfs=str(sysfs)) as bench:
        source = bench.events[0].source
        bench.module.set_indicator(source, Indicator.READY)
        assert colour(sysfs) == (0, 0, 96)  # blue

        bench.module.set_indicator(source, Indicator.WARNING)  # orange, blinking
        await asyncio.sleep(0.02)
        assert colour(sysfs) == (255, 64, 0)
        await asyncio.sleep(0.05)
        assert colour(sysfs) == (0, 0, 0)

        bench.module.set_indicator(source, Indicator.PGM)
        await asyncio.sleep(0.1)
        assert colour(sysfs) == (255, 0, 0)  # blinking stopped

    assert colour(sysfs) == (0, 0, 96)  # back to blue when the program ends


async def test_light_bar_not_writable_is_logged_once(tmp_path, caplog):
    if os.geteuid() == 0:
        pytest.skip("root can write anyway")
    sysfs = light_bar(tmp_path)
    for led in (sysfs / "event20" / "device" / "device" / "leds").glob("*/brightness"):
        led.chmod(0o444)  # as without the udev rule
    async with Bench(gamepad(), sysfs=str(sysfs)) as bench:
        source = bench.events[0].source
        bench.module.set_indicator(source, Indicator.READY)
        bench.module.set_indicator(source, Indicator.PVW)

    assert caplog.text.count("light bar not writable") == 1
    assert "udev rule" in caplog.text


async def test_rumble_patterns():
    pad = gamepad()
    async with Bench(pad) as bench:
        source = bench.events[0].source
        bench.module.pulse(source, Pulse.STORED)
        await asyncio.sleep(0.4)
        stored = list(pad.rumbles)
        bench.module.pulse(source, Pulse.ERROR)
        await asyncio.sleep(0.45)

    assert stored == [(0x6000, 0x6000, 120), (0x6000, 0x6000, 120)]  # two short pulses
    assert pad.rumbles[2:] == [(0xFFFF, 0xFFFF, 400)]  # one long, strong pulse
    assert pad.erased == 3  # every effect is removed from the gamepad after use


async def test_no_rumble_is_logged_once(caplog):
    pad = gamepad()
    pad.no_rumble = True
    async with Bench(pad) as bench:
        source = bench.events[0].source
        bench.module.pulse(source, Pulse.CONFIRM)
        await settle()
        bench.module.pulse(source, Pulse.ERROR)
        await settle()

    assert caplog.text.count("rumble not available") == 1


async def test_feedback_for_an_unknown_source_is_ignored():
    async with Bench(gamepad()) as bench:
        bench.module.set_indicator("evdev:0000:0000:gone", Indicator.READY)
        bench.module.pulse("evdev:0000:0000:gone", Pulse.ERROR)
