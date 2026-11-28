"""Gamepads read through Linux evdev (/dev/input/event*).

- Discovery: the device list is read again every `scan_interval_s`, which
  handles hot plugging without udev. Only gamepads are kept. The motion
  sensors and the touchpad of a DualShock 4 are separate devices: ignored.
- Axes are normalised to -1..1 from their kernel range (absinfo); buttons
  give pressed/released, key repeats are dropped.
- A read error (unplugged) emits DeviceLost; the device is forgotten until
  it comes back.
- Source id: "evdev:<vendor>:<product>:<id>", where <id> is the device's
  unique number when it has one (a DualShock 4 gives its Bluetooth address,
  also over USB: same id on any port), else its USB port (phys, or the
  /dev/input/by-path link), else its /dev/input path.

Reading needs the user to be in the "input" group.
"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

import evdev
from evdev import ecodes

from osmiracam_agent.control.inputs import register
from osmiracam_agent.control.inputs.base import (
    Axis,
    Button,
    DeviceAdded,
    DeviceInfo,
    DeviceLost,
    Emit,
    InputEvent,
    InputModule,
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
    ) -> None:
        self._scan_interval_s = scan_interval_s
        self._grab = grab  # exclusive access: events do not reach other programs
        self._list_devices = list_devices
        self._open_device = open_device
        self._seen: set[str] = set()  # paths already opened or ignored
        self._tasks: dict[str, asyncio.Task[None]] = {}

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
        try:
            if self._grab:
                device.grab()
            await emit(DeviceAdded(reader.source, info))
            async for raw in device.async_read_loop():
                event = reader.translate(raw)
                if event is not None:
                    await emit(event)
        except OSError as exc:
            log.warning("gamepad lost: %s (%s)", info.name, exc)
        finally:
            with contextlib.suppress(OSError):
                device.close()
            self._tasks.pop(device.path, None)
            self._seen.discard(device.path)
            await emit(DeviceLost(reader.source))
