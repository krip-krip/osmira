"""Gamepads read through Linux evdev (/dev/input/event*).

- Discovery: the device list is read again every `scan_interval_s`, which
  handles hot plugging without udev. Only gamepads are kept. The motion
  sensors and the touchpad of a DualShock 4 are separate devices: ignored.
- Axes are normalised to -1..1 from their kernel range (absinfo); buttons
  give pressed/released, key repeats are dropped.
- A read error (unplugged) emits DeviceLost; the device is forgotten until
  it comes back. Stopping the module also emits it (closed=True), so that
  nothing keeps moving.
- Source id: "evdev:<vendor>:<product>:<id>", where <id> is the device's
  unique number when it has one (a DualShock 4 gives its Bluetooth address,
  also over USB: same id on any port), else its USB port (phys, or the
  /dev/input/by-path link), else its /dev/input path.
- Feedback: the light bar is set through the LEDs of the device in sysfs
  (DualShock 4: "<name>:red|green|blue", hid-playstation), the rumble through
  a force feedback effect (FF_RUMBLE). Feedback never stops the driving: a
  problem is logged once, then ignored.

Reading needs the user to be in the "input" group; the light bar needs the
udev rule of modules/osmiracam/udev/ (the LEDs belong to root otherwise).
"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

import evdev
from evdev import ecodes, ff

from osmiracam_agent.control.inputs import register
from osmiracam_agent.control.inputs.base import (
    Axis,
    Button,
    DeviceAdded,
    DeviceInfo,
    DeviceLost,
    Emit,
    Indicator,
    InputEvent,
    InputModule,
    Pulse,
)

log = logging.getLogger(__name__)


class RawEvent(Protocol):
    type: int
    code: int
    value: int


class Range(Protocol):
    min: int
    max: int


class Ids(Protocol):
    vendor: int
    product: int


class Device(Protocol):
    """What is used of evdev.InputDevice (fake devices in the tests)."""

    path: str
    name: str
    phys: str
    uniq: str
    info: Ids

    def capabilities(self, verbose: bool = False, absinfo: bool = True) -> dict[int, list[int]]: ...
    def input_props(self) -> list[int]: ...
    def absinfo(self, axis_num: int) -> Range: ...
    def async_read_loop(self) -> AsyncIterator[RawEvent]: ...
    def grab(self) -> None: ...
    def close(self) -> None: ...
    def upload_effect(self, effect: ff.Effect) -> int: ...
    def erase_effect(self, ff_id: int) -> None: ...
    def write(self, etype: int, code: int, value: int) -> None: ...


@dataclass(frozen=True)
class Verdict:
    kind: str | None  # "gamepad", or None: ignored
    reason: str


def classify(device: Device) -> Verdict:
    """Keep gamepads only, and say why a device is ignored."""
    props = device.input_props()
    if ecodes.INPUT_PROP_ACCELEROMETER in props:
        return Verdict(None, "motion sensors")
    if ecodes.INPUT_PROP_POINTER in props or ecodes.INPUT_PROP_BUTTONPAD in props:
        return Verdict(None, "touchpad")
    caps = device.capabilities(absinfo=False)
    keys = set(caps.get(ecodes.EV_KEY, []))
    if ecodes.BTN_GAMEPAD in keys and caps.get(ecodes.EV_ABS):
        return Verdict("gamepad", "gamepad")
    if ecodes.KEY_A in keys:
        return Verdict(None, "keyboard (not supported yet)")
    if ecodes.BTN_MOUSE in keys:
        return Verdict(None, "mouse")
    return Verdict(None, "not a gamepad")


def code_name(event_type: int, code: int) -> str:
    """evdev name of a code; one name when the kernel gives several
    (BTN_SOUTH rather than BTN_A or BTN_GAMEPAD)."""
    table = ecodes.ABS if event_type == ecodes.EV_ABS else ecodes.BTN | ecodes.KEY
    names = table.get(code, f"{event_type}:{code}")
    if isinstance(names, str):
        return names
    compass = [n for n in names if n.split("_")[-1] in ("SOUTH", "EAST", "NORTH", "WEST")]
    return (compass or list(names))[0]


def normalise(value: int, minimum: int, maximum: int) -> float:
    """Kernel axis value to -1..1 (the middle of the range is 0)."""
    if maximum <= minimum:
        return 0.0
    centre = (minimum + maximum) / 2
    return max(-1.0, min(1.0, (value - centre) / ((maximum - minimum) / 2)))


BY_PATH_DIR = "/dev/input/by-path"


def by_path_name(path: str, by_path_dir: str = BY_PATH_DIR) -> str:
    """Name of the /dev/input/by-path link to `path` (its USB port), or ""."""
    try:
        entries = list(os.scandir(by_path_dir))
    except OSError:
        return ""
    target = os.path.realpath(path)
    for entry in sorted(entries, key=lambda e: e.name):
        if "-event" in entry.name and os.path.realpath(entry.path) == target:
            return entry.name
    return ""


def source_id(device: Device, by_path_dir: str = BY_PATH_DIR) -> str:
    """Stable id of a device: unique number, else USB port, else path."""
    info = device.info
    ident = device.uniq or device.phys or by_path_name(device.path, by_path_dir) or device.path
    return f"evdev:{info.vendor:04x}:{info.product:04x}:{ident}"


# --- feedback: light bar and rumble ----------------------------------------------

SYSFS_INPUT_DIR = "/sys/class/input"
UDEV_HINT = "install the udev rule of modules/osmiracam/udev/ (see the agent README)"

Rgb = tuple[int, int, int]
COLOURS: dict[Indicator, Rgb] = {
    Indicator.READY: (0, 0, 96),  # blue
    Indicator.WARNING: (255, 64, 0),  # orange, blinking
    Indicator.PGM: (255, 0, 0),
    Indicator.PVW: (0, 255, 0),
    Indicator.OFF: (0, 0, 0),
}
BLINK = {Indicator.WARNING}
BLINK_HALF_PERIOD_S = 0.25  # 2 Hz

# (strong, weak) magnitudes 0..65535, duration (ms), then a pause (ms).
RUMBLES: dict[Pulse, tuple[tuple[int, int, int, int], ...]] = {
    Pulse.CONFIRM: ((0x6000, 0x6000, 120, 0),),
    Pulse.STORED: ((0x6000, 0x6000, 120, 120), (0x6000, 0x6000, 120, 0)),
    Pulse.ERROR: ((0xFFFF, 0xFFFF, 400, 0),),
}


def find_leds(device_path: str, sysfs_input_dir: str = SYSFS_INPUT_DIR) -> dict[str, str]:
    """brightness files of the red, green and blue LEDs of an input device."""
    leds_dir = os.path.join(sysfs_input_dir, os.path.basename(device_path), "device/device/leds")
    try:
        names = os.listdir(leds_dir)
    except OSError:
        return {}
    leds = {}
    for name in names:
        colour = name.rsplit(":", 1)[-1]
        if colour in ("red", "green", "blue"):
            leds[colour] = os.path.join(leds_dir, name, "brightness")
    return leds if len(leds) == 3 else {}


class _Feedback:
    """Light bar and rumble of one gamepad."""

    def __init__(self, device: Device, sysfs_input_dir: str = SYSFS_INPUT_DIR) -> None:
        self._device = device
        self._leds = find_leds(device.path, sysfs_input_dir)
        self._led_failed = False
        self._rumble_failed = False
        self._indicator: Indicator | None = None
        self._blink: asyncio.Task[None] | None = None
        self._rumble: asyncio.Task[None] | None = None

    def set_indicator(self, indicator: Indicator) -> None:
        if indicator == self._indicator:
            return
        self._indicator = indicator
        if self._blink is not None:
            self._blink.cancel()
            self._blink = None
        colour = COLOURS[indicator]
        if indicator in BLINK:
            self._blink = asyncio.create_task(self._blinking(colour))
        else:
            self._write(colour)

    async def _blinking(self, colour: Rgb) -> None:
        while True:
            self._write(colour)
            await asyncio.sleep(BLINK_HALF_PERIOD_S)
            self._write(COLOURS[Indicator.OFF])
            await asyncio.sleep(BLINK_HALF_PERIOD_S)

    def _write(self, colour: Rgb) -> None:
        if self._led_failed:
            return
        if not self._leds:
            self._led_failed = True
            log.info("%s: no light bar found", self._device.path)
            return
        try:
            for name, value in zip(("red", "green", "blue"), colour, strict=True):
                with open(self._leds[name], "w", encoding="ascii") as led:
                    led.write(str(value))
        except OSError as exc:
            self._led_failed = True
            log.warning("%s: light bar not writable (%s): %s", self._device.path, exc, UDEV_HINT)

    def pulse(self, pulse: Pulse) -> None:
        if self._rumble_failed:
            return
        if self._rumble is not None:
            self._rumble.cancel()
        self._rumble = asyncio.create_task(self._rumbling(RUMBLES[pulse]))

    async def _rumbling(self, steps: tuple[tuple[int, int, int, int], ...]) -> None:
        for strong, weak, length_ms, pause_ms in steps:
            effect = ff.Effect(
                ecodes.FF_RUMBLE,
                -1,  # new effect
                0,
                ff.Trigger(0, 0),
                ff.Replay(length_ms, 0),
                ff.EffectType(ff_rumble_effect=ff.Rumble(strong, weak)),
            )
            try:
                effect_id = self._device.upload_effect(effect)
            except OSError as exc:
                self._rumble_failed = True
                log.warning("%s: rumble not available (%s)", self._device.path, exc)
                return
            try:
                self._device.write(ecodes.EV_FF, effect_id, 1)
                await asyncio.sleep((length_ms + pause_ms) / 1000)
            except OSError as exc:
                self._rumble_failed = True
                log.warning("%s: rumble not available (%s)", self._device.path, exc)
                return
            finally:
                with contextlib.suppress(OSError):
                    self._device.erase_effect(effect_id)

    def close(self, restore: bool) -> None:
        """Stop blinking and rumbling; back to the ready colour if the device
        is still there (the program ends)."""
        for task in (self._blink, self._rumble):
            if task is not None:
                task.cancel()
        if restore and self._indicator not in (None, Indicator.READY):
            self._write(COLOURS[Indicator.READY])


class _Reader:
    """Translate the raw events of one device."""

    def __init__(self, device: Device, by_path_dir: str = BY_PATH_DIR) -> None:
        self.source = source_id(device, by_path_dir)
        self._ranges: dict[int, tuple[int, int]] = {}
        for code in device.capabilities(absinfo=False).get(ecodes.EV_ABS, []):
            info = device.absinfo(code)
            self._ranges[code] = (info.min, info.max)

    def translate(self, event: RawEvent) -> InputEvent | None:
        if event.type == ecodes.EV_ABS and event.code in self._ranges:
            low, high = self._ranges[event.code]
            name = code_name(ecodes.EV_ABS, event.code)
            return Axis(self.source, name, normalise(event.value, low, high))
        if event.type == ecodes.EV_KEY and event.value in (0, 1):  # 2 = key repeat
            return Button(self.source, code_name(ecodes.EV_KEY, event.code), event.value == 1)
        return None


@register
class EvdevInput(InputModule):
    name = "evdev"
    label = "USB gamepad (Linux evdev)"

    def __init__(
        self,
        scan_interval_s: float = 1.0,
        grab: bool = False,
        list_devices: Callable[[], Iterable[str]] = evdev.list_devices,
        open_device: Callable[[str], Device] = evdev.InputDevice,
        sysfs_input_dir: str = SYSFS_INPUT_DIR,
    ) -> None:
        self._scan_interval_s = scan_interval_s
        self._grab = grab  # exclusive access: events do not reach other programs
        self._list_devices = list_devices
        self._open_device = open_device
        self._seen: set[str] = set()  # paths already opened or ignored
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._sysfs_input_dir = sysfs_input_dir
        self._feedback: dict[str, _Feedback] = {}  # source -> light bar and rumble

    def set_indicator(self, source: str, indicator: Indicator) -> None:
        feedback = self._feedback.get(source)
        if feedback is not None:
            feedback.set_indicator(indicator)

    def pulse(self, source: str, pulse: Pulse) -> None:
        feedback = self._feedback.get(source)
        if feedback is not None:
            feedback.pulse(pulse)

    async def run(self, emit: Emit) -> None:
        try:
            while True:
                self._scan(emit)
                await asyncio.sleep(self._scan_interval_s)
        finally:
            for task in self._tasks.values():
                task.cancel()
            for task in list(self._tasks.values()):
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def _scan(self, emit: Emit) -> None:
        present = set(self._list_devices())
        self._seen &= present | set(self._tasks)  # a removed path can come back
        for path in sorted(present - self._seen):
            self._seen.add(path)
            try:
                device = self._open_device(path)
            except OSError as exc:
                log.debug("%s: cannot open (%s)", path, exc)
                continue
            verdict = classify(device)
            if verdict.kind is None:
                device.close()
                continue
            self._tasks[path] = asyncio.create_task(self._follow(device, emit), name=path)

    async def _follow(self, device: Device, emit: Emit) -> None:
        reader = _Reader(device)
        info = DeviceInfo(
            name=device.name,
            vendor=device.info.vendor,
            product=device.info.product,
            kind="gamepad",
            path=device.path,
        )
        log.info("gamepad connected: %s (%s, %s)", info.name, info.usb_id, device.path)
        feedback = _Feedback(device, self._sysfs_input_dir)
        self._feedback[reader.source] = feedback
        lost = False
        try:
            if self._grab:
                device.grab()
            await emit(DeviceAdded(reader.source, info))
            async for raw in device.async_read_loop():
                event = reader.translate(raw)
                if event is not None:
                    await emit(event)
        except OSError as exc:
            lost = True
            log.warning("gamepad lost: %s (%s)", info.name, exc)
        finally:
            self._feedback.pop(reader.source, None)
            feedback.close(restore=not lost)
            with contextlib.suppress(OSError):
                device.close()
            self._tasks.pop(device.path, None)
            self._seen.discard(device.path)
            await emit(DeviceLost(reader.source, closed=not lost))
