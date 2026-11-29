"""Mapping: a profile turns input events into generic actions (ADR 0016).

A profile is plain JSON (the Core will keep a library of them):

    {"id": "ds4-default", "label": "DualShock 4 (default)",
     "match": {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]},
     "long_press_s": 1.5,
     "rumble": {"camera_error": false, "preset_store": false, "preset_recall": false},
     "axes": {"ABS_X": {"action": "pan", "deadzone": 0.15, "curve": 2.0},
              "ABS_Z": {"action": "focus", "range": "trigger", "direction": -1},
              "ABS_HAT0X": {"action": "select_source"}},
     "buttons": {"BTN_SOUTH": {"action": "preset", "number": 1},
                 "BTN_TL": {"action": "select_source", "target": "previous"}}}

Axes: pan, tilt, zoom or focus, with a dead zone, a curve (exponent), an
inversion and a maximum speed. A "trigger" rests at -1 and gives 0..1, signed
by "direction". Several controls on the same axis of one device add up (L2 =
focus near, R2 = focus far). An axis can also switch sources
("select_source", the D-pad): pushed to the negative side = previous source,
to the positive side = next ("invert" swaps them), once per push.

Buttons: "speed" (an axis at a speed while held), "preset" (short press =
recall on release, held `long_press_s` = store), "select_source", "stop",
"autofocus".

"rumble": the device vibrates on a camera error, a preset stored, a preset
recalled, each chosen separately (all off by default).

Safety stays in the controller: a lost device is passed on to it.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from osmiracam_agent.control.actions import (
    Action,
    AutoFocus,
    Axis,
    PresetRecall,
    PresetStore,
    SelectSource,
    Speed,
    Stop,
    clamp,
)
from osmiracam_agent.control.inputs import base

log = logging.getLogger(__name__)

PRESETS_MAX = 100
DEADZONE_MAX = 0.9
SPEED_STEP = 0.01  # speeds are rounded: stick noise does not make new commands

EmitAction = Callable[[str, Action], Awaitable[None]]
DeviceGone = Callable[[str], Awaitable[None]]


class ProfileError(ValueError):
    """The profile is not valid; the message says where."""


# --- profile ----------------------------------------------------------------------


@dataclass(frozen=True)
class AxisMap:
    axis: Axis
    deadzone: float = 0.1
    curve: float = 1.0
    invert: bool = False
    max_speed: float = 1.0
    range: Literal["stick", "trigger"] = "stick"
    direction: int = 1  # trigger only: +1 or -1

    def speed(self, value: float) -> float:
        """Input value (-1..1) to a speed (-1..1)."""
        value = clamp(value)
        if self.range == "trigger":
            magnitude, sign = (value + 1) / 2, self.direction
        else:
            magnitude, sign = abs(value), (1 if value >= 0 else -1)
        if magnitude <= self.deadzone:
            return 0.0
        if self.invert:
            sign = -sign
        scaled = ((magnitude - self.deadzone) / (1 - self.deadzone)) ** self.curve
        return _round(sign * scaled * self.max_speed)


@dataclass(frozen=True)
class SelectAxis:
    """An axis that switches sources: negative = previous, positive = next."""

    invert: bool = False
    threshold: float = 0.5

    def direction(self, value: float) -> int:
        """-1 (previous), 0 (at rest) or +1 (next)."""
        if abs(value) < self.threshold:
            return 0
        sign = 1 if value > 0 else -1
        return -sign if self.invert else sign


@dataclass(frozen=True)
class Rumble:
    """When the device vibrates; all off by default."""

    camera_error: bool = False
    preset_store: bool = False
    preset_recall: bool = False

    def wanted(self, pulse: base.Pulse) -> bool:
        return {
            base.Pulse.ERROR: self.camera_error,
            base.Pulse.STORED: self.preset_store,
            base.Pulse.CONFIRM: self.preset_recall,
        }[pulse]


@dataclass(frozen=True)
class SpeedButton:
    axis: Axis
    value: float


@dataclass(frozen=True)
class PresetButton:
    number: int


@dataclass(frozen=True)
class ActionButton:
    action: SelectSource | Stop | AutoFocus


ButtonMap = SpeedButton | PresetButton | ActionButton


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    input: str  # input module name, e.g. "evdev"
    usb_ids: tuple[str, ...]  # empty: any device of that input
    axes: Mapping[str, AxisMap | SelectAxis] = field(default_factory=dict)
    buttons: Mapping[str, ButtonMap] = field(default_factory=dict)
    long_press_s: float = 1.5
    rumble: Rumble = Rumble()

    def matches(self, input_name: str, usb_id: str) -> bool:
        return self.input == input_name and (not self.usb_ids or usb_id in self.usb_ids)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Profile":
        if not isinstance(data, Mapping):
            raise ProfileError("a profile is a JSON object")
        profile_id = _text(data, "id", "profile")
        where = f"profile {profile_id!r}"
        match = data.get("match", {})
        if not isinstance(match, Mapping):
            raise ProfileError(f"{where}: 'match' must be an object")
        usb_ids = match.get("usb_ids", [])
        if not isinstance(usb_ids, list) or not all(isinstance(u, str) for u in usb_ids):
            raise ProfileError(f"{where}: 'match.usb_ids' must be a list of 'vvvv:pppp'")
        long_press_s = _number(data, "long_press_s", where, 1.5, 0.2, 10.0)
        rumble = _rumble(data.get("rumble", {}), where)
        axes = data.get("axes", {})
        buttons = data.get("buttons", {})
        if not isinstance(axes, Mapping) or not isinstance(buttons, Mapping):
            raise ProfileError(f"{where}: 'axes' and 'buttons' must be objects")
        return cls(
            id=profile_id,
            label=str(data.get("label", profile_id)),
            input=str(match.get("input", "evdev")),
            usb_ids=tuple(u.lower() for u in usb_ids),
            axes={code: _axis_map(spec, f"{where}, axis {code}") for code, spec in axes.items()},
            buttons={
                code: _button_map(spec, f"{where}, button {code}") for code, spec in buttons.items()
            },
            long_press_s=long_press_s,
            rumble=rumble,
        )


def match_profile(profiles: Iterable[Profile], input_name: str, usb_id: str) -> Profile | None:
    """The first profile for this device, or None (device ignored)."""
    return next((p for p in profiles if p.matches(input_name, usb_id)), None)


def _round(value: float) -> float:
    return round(round(value / SPEED_STEP) * SPEED_STEP, 2) + 0.0  # no -0.0


def _text(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ProfileError(f"{where}: '{key}' must be a non-empty text")
    return value


def _number(
    data: Mapping[str, Any], key: str, where: str, default: float, low: float, high: float
) -> float:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ProfileError(f"{where}: '{key}' must be a number")
    if not low <= value <= high:
        raise ProfileError(f"{where}: '{key}' must be between {low} and {high}")
    return float(value)


def _axis(value: object, where: str) -> Axis:
    try:
        return Axis(str(value))
    except ValueError:
        choices = ", ".join(a.value for a in Axis)
        raise ProfileError(f"{where}: unknown axis {value!r} (one of {choices})") from None


def _rumble(spec: object, where: str) -> Rumble:
    if not isinstance(spec, Mapping):
        raise ProfileError(f"{where}: 'rumble' must be an object (camera_error, ...)")
    known = {f for f in Rumble.__dataclass_fields__}
    unknown = set(spec) - known
    if unknown:
        raise ProfileError(f"{where}: unknown rumble setting {sorted(unknown)[0]!r}")
    for key, value in spec.items():
        if not isinstance(value, bool):
            raise ProfileError(f"{where}: 'rumble.{key}' must be true or false")
    return Rumble(**spec)


def _axis_map(spec: object, where: str) -> AxisMap | SelectAxis:
    if not isinstance(spec, Mapping):
        raise ProfileError(f"{where}: must be an object")
    if spec.get("action") in ("select_source", "select_camera"):  # older name
        invert = spec.get("invert", False)
        if not isinstance(invert, bool):
            raise ProfileError(f"{where}: 'invert' must be true or false")
        return SelectAxis(invert=invert)
    range_ = spec.get("range", "stick")
    if range_ not in ("stick", "trigger"):
        raise ProfileError(f"{where}: 'range' must be 'stick' or 'trigger'")
    direction = spec.get("direction", 1)
    if direction not in (1, -1):
        raise ProfileError(f"{where}: 'direction' must be 1 or -1")
    invert = spec.get("invert", False)
    if not isinstance(invert, bool):
        raise ProfileError(f"{where}: 'invert' must be true or false")
    return AxisMap(
        axis=_axis(spec.get("action"), where),
        deadzone=_number(spec, "deadzone", where, 0.1, 0.0, DEADZONE_MAX),
        curve=_number(spec, "curve", where, 1.0, 0.2, 5.0),
        invert=invert,
        max_speed=_number(spec, "max_speed", where, 1.0, 0.0, 1.0),
        range=range_,
        direction=direction,
    )


def _button_map(spec: object, where: str) -> ButtonMap:
    if not isinstance(spec, Mapping):
        raise ProfileError(f"{where}: must be an object")
    match spec.get("action"):
        case "speed":
            value = _number(spec, "value", where, 0.0, -1.0, 1.0)
            return SpeedButton(_axis(spec.get("axis"), where), value)
        case "preset":
            number = spec.get("number")
            if isinstance(number, bool) or not isinstance(number, int):
                raise ProfileError(f"{where}: 'number' must be a whole number")
            if not 1 <= number <= PRESETS_MAX:
                raise ProfileError(f"{where}: preset number must be 1 to {PRESETS_MAX}")
            return PresetButton(number)
        case "select_source" | "select_camera":  # select_camera: name before ADR 0017
            target = spec.get("target")
            valid = target in ("previous", "next") or (
                isinstance(target, int) and not isinstance(target, bool) and target >= 1
            )
            if not valid:
                raise ProfileError(f"{where}: 'target' must be 'previous', 'next' or a number")
            return ActionButton(SelectSource(target))
        case "stop":
            return ActionButton(Stop())
        case "autofocus":
            on = spec.get("on")
            if not isinstance(on, bool):
                raise ProfileError(f"{where}: 'on' must be true or false")
            return ActionButton(AutoFocus(on))
        case other:
            raise ProfileError(
                f"{where}: unknown action {other!r} "
                "(speed, preset, select_source, stop or autofocus)"
            )


# --- mapper -------------------------------------------------------------------------


@dataclass
class _Device:
    profile: Profile
    info: base.DeviceInfo
    contributions: dict[str, tuple[Axis, float]] = field(default_factory=dict)  # code -> speed
    sent: dict[Axis, float] = field(default_factory=dict)  # last speed emitted per axis
    held: dict[str, asyncio.Task[None] | None] = field(default_factory=dict)  # preset buttons
    pushed: dict[str, int] = field(default_factory=dict)  # select_source axes: -1, 0, +1


class Mapper:
    """Events of every device → actions, each device with its own profile.

    `emit(source, action)` and `device_lost(source)` are usually
    Controller.handle and Controller.device_lost. Sources are
    "<input module>:..." (e.g. "evdev:054c:09cc:..."): the prefix chooses the
    profiles of that input module.
    """

    def __init__(
        self,
        profiles: Sequence[Profile],
        emit: EmitAction,
        device_lost: DeviceGone,
        allow_store: bool = True,
    ) -> None:
        self._profiles = profiles
        self._emit = emit
        self._device_lost = device_lost
        self.allow_store = allow_store
        self._devices: dict[str, _Device] = {}

    @property
    def sources(self) -> list[str]:
        """Connected devices that have a profile."""
        return list(self._devices)

    def profile(self, source: str) -> Profile | None:
        """Profile of a connected device (None: unknown or ignored)."""
        device = self._devices.get(source)
        return device.profile if device else None

    async def handle(self, event: base.InputEvent) -> None:
        match event:
            case base.DeviceAdded(source=source, info=info):
                await self._added(source, info)
            case base.DeviceLost(source=source):
                await self._lost(source)
            case base.Axis(source=source, code=code, value=value):
                device = self._devices.get(source)
                axis_map = device.profile.axes.get(code) if device else None
                if device is None or axis_map is None:
                    return
                if isinstance(axis_map, SelectAxis):
                    await self._select(source, device, code, axis_map.direction(value))
                else:
                    await self._contribute(
                        source, device, code, axis_map.axis, axis_map.speed(value)
                    )
            case base.Button(source=source, code=code, pressed=pressed):
                device = self._devices.get(source)
                button = device.profile.buttons.get(code) if device else None
                if device is not None and button is not None:
                    await self._button(source, device, code, button, pressed)

    async def _added(self, source: str, info: base.DeviceInfo) -> None:
        if source in self._devices:
            await self._lost(source)  # announced again: start from a clean state
        input_name = source.split(":", 1)[0]
        profile = match_profile(self._profiles, input_name, info.usb_id)
        if profile is None:
            log.warning("%s (%s): no profile, device ignored", info.name, info.usb_id)
            return
        log.info("%s (%s): profile %s", info.name, info.usb_id, profile.id)
        self._devices[source] = _Device(profile, info)

    async def set_profiles(self, profiles: Sequence[Profile]) -> None:
        """New profiles (e.g. from the Core). Connected devices whose profile
        changes are stopped, then start again from a clean state."""
        self._profiles = profiles
        for source, device in list(self._devices.items()):
            input_name = source.split(":", 1)[0]
            if match_profile(profiles, input_name, device.info.usb_id) != device.profile:
                await self._lost(source)  # stops what it was moving
                await self._added(source, device.info)

    async def _lost(self, source: str) -> None:
        device = self._devices.pop(source, None)
        if device is not None:
            for task in device.held.values():
                if task is not None:
                    task.cancel()
        await self._device_lost(source)

    async def _contribute(
        self, source: str, device: _Device, code: str, axis: Axis, speed: float
    ) -> None:
        device.contributions[code] = (axis, speed)
        total = _round(clamp(sum(s for a, s in device.contributions.values() if a == axis)))
        if device.sent.get(axis, 0.0) != total:
            device.sent[axis] = total
            await self._emit(source, Speed(axis, total))

    async def _select(self, source: str, device: _Device, code: str, direction: int) -> None:
        """One source switch per push: back to rest before the next one."""
        before = device.pushed.get(code, 0)
        device.pushed[code] = direction
        if direction != 0 and before == 0:
            await self._emit(source, SelectSource("next" if direction > 0 else "previous"))

    async def _button(
        self, source: str, device: _Device, code: str, button: ButtonMap, pressed: bool
    ) -> None:
        match button:
            case SpeedButton(axis=axis, value=value):
                await self._contribute(source, device, code, axis, value if pressed else 0.0)
            case ActionButton(action=action):
                if pressed:
                    await self._emit(source, action)
            case PresetButton(number=number):
                if pressed:
                    if code not in device.held:
                        device.held[code] = asyncio.create_task(
                            self._long_press(source, device, code, number)
                        )
                    return
                if code not in device.held:
                    return  # release without a press (pressed before the profile)
                task = device.held.pop(code)
                if task is not None and not task.done():
                    task.cancel()
                    await self._emit(source, PresetRecall(number))

    async def _long_press(self, source: str, device: _Device, code: str, number: int) -> None:
        await asyncio.sleep(device.profile.long_press_s)
        device.held[code] = None  # long press done: nothing on release
        if self.allow_store:
            await self._emit(source, PresetStore(number))
        else:
            log.warning("preset %d: long press, but storing presets is disabled", number)
