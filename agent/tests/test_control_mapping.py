"""Mapping: profile → actions, with the built-in DualShock 4 profile (no hardware)."""

import asyncio
import dataclasses

import pytest

from osmiracam_agent.control import controllers, profiles
from osmiracam_agent.control.actions import (
    AutoFocus,
    Axis,
    PresetRecall,
    PresetStore,
    SelectSource,
    Speed,
    Stop,
)
from osmiracam_agent.control.inputs import base
from osmiracam_agent.control.mapping import (
    AxisMap,
    Mapper,
    Profile,
    ProfileError,
    Rumble,
    match_profile,
)

pytestmark = pytest.mark.anyio

PAD = "evdev:054c:05c4:90:fb:a6:b8:c3:00"
DS4 = base.DeviceInfo("Wireless Controller", 0x054C, 0x05C4, "gamepad")


# --- axes ---------------------------------------------------------------------------


def test_dead_zone_curve_and_max_speed():
    axis = AxisMap(Axis.PAN, deadzone=0.15, curve=2.0, max_speed=0.8)

    assert axis.speed(0.0) == 0.0
    assert axis.speed(0.15) == 0.0  # a stick resting off-centre does not move
    assert axis.speed(-0.1) == 0.0
    assert axis.speed(1.0) == 0.8
    assert axis.speed(-1.0) == -0.8
    assert axis.speed(0.575) == pytest.approx(0.2, abs=0.01)  # half of the travel, squared


def test_invert():
    assert AxisMap(Axis.TILT, deadzone=0.0, invert=True).speed(-1.0) == 1.0  # stick up = -1


def test_trigger_rests_at_minus_one():
    near = AxisMap(Axis.FOCUS, deadzone=0.05, range="trigger", direction=-1, max_speed=0.4)

    assert near.speed(-1.0) == 0.0
    assert near.speed(1.0) == -0.4
    assert near.speed(0.0) == pytest.approx(-0.4 * (0.5 - 0.05) / 0.95, abs=0.01)


def test_speeds_are_rounded():
    assert AxisMap(Axis.PAN, deadzone=0.0).speed(0.123456) == 0.12


# --- profiles -----------------------------------------------------------------------


def test_builtin_ds4_profile_uses_real_ds4_codes():
    [ds4] = profiles.builtin()
    model = controllers.model_for("054c:05c4")
    codes = {c.code for c in model.controls}

    assert ds4.matches("evdev", "054c:05c4") and ds4.matches("evdev", "054c:09cc")
    assert set(ds4.axes) <= codes and set(ds4.buttons) <= codes
    assert ds4.axes["ABS_X"].deadzone == 0.15
    assert ds4.rumble == Rumble()  # all off: enabled per profile, in the Core


def test_match_profile():
    generic = Profile("any", "Any gamepad", "evdev", ())
    [ds4] = profiles.builtin()

    assert match_profile([ds4, generic], "evdev", "054c:09cc") is ds4
    assert match_profile([ds4, generic], "evdev", "045e:028e") is generic
    assert match_profile([ds4], "midi", "054c:09cc") is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": ""}, "'id'"),
        ({"axes": {"ABS_X": {"action": "roll"}}}, "unknown axis 'roll'"),
        ({"axes": {"ABS_X": {"action": "pan", "deadzone": 0.95}}}, "'deadzone'"),
        ({"axes": {"ABS_Z": {"action": "focus", "range": "pedal"}}}, "'range'"),
        ({"buttons": {"BTN_SOUTH": {"action": "preset", "number": 101}}}, "1 to 100"),
        ({"buttons": {"BTN_SOUTH": {"action": "jump"}}}, "unknown action 'jump'"),
        ({"buttons": {"BTN_TL": {"action": "select_source", "target": "up"}}}, "'target'"),
        ({"buttons": {"BTN_START": {"action": "autofocus"}}}, "'on'"),
        ({"match": {"usb_ids": "054c:09cc"}}, "usb_ids"),
        ({"rumble": "yes"}, "'rumble'"),
        ({"rumble": {"camera_error": "yes"}}, "rumble.camera_error"),
        ({"rumble": {"always": True}}, "unknown rumble setting 'always'"),
        ({"axes": {"ABS_HAT0X": {"action": "select_source", "invert": 1}}}, "'invert'"),
    ],
)
def test_invalid_profiles_are_explained(change, message):
    data = {**profiles.DS4_DEFAULT, **change}

    with pytest.raises(ProfileError, match=message):
        Profile.from_dict(data)


# --- mapper -------------------------------------------------------------------------


class Bench:
    """A mapper with the DS4 profile; records actions and lost devices."""

    def __init__(
        self, allow_store: bool = True, long_press_s: float = 0.05, profile: Profile | None = None
    ) -> None:
        profile = profile or profiles.builtin()[0]
        self.profile = dataclasses.replace(profile, long_press_s=long_press_s)
        self.actions: list[tuple[str, object]] = []
        self.lost: list[str] = []
        self.mapper = Mapper([self.profile], self._emit, self._lost, allow_store)

    async def _emit(self, source, action):
        self.actions.append((source, action))

    async def _lost(self, source):
        self.lost.append(source)

    async def send(self, *events):
        for event in events:
            await self.mapper.handle(event)

    def only(self):
        return [action for _, action in self.actions]


async def plugged(**kwargs) -> Bench:
    bench = Bench(**kwargs)
    await bench.send(base.DeviceAdded(PAD, DS4))
    return bench


async def test_sticks_give_speeds_only_when_they_change():
    bench = await plugged()
    await bench.send(
        base.Axis(PAD, "ABS_X", 1.0),
        base.Axis(PAD, "ABS_X", 1.0),
        base.Axis(PAD, "ABS_Y", -1.0),  # stick up: tilt up
        base.Axis(PAD, "ABS_Y", 0.02),  # noise at rest
        base.Axis(PAD, "ABS_Y", 0.01),
        base.Axis(PAD, "ABS_X", 0.1),  # released slowly, inside the dead zone
    )

    assert bench.only() == [
        Speed(Axis.PAN, 1.0),
        Speed(Axis.TILT, 1.0),
        Speed(Axis.TILT, 0.0),
        Speed(Axis.PAN, 0.0),
    ]
    assert {source for source, _ in bench.actions} == {PAD}


async def test_two_triggers_on_the_same_axis_add_up():
    bench = await plugged()
    await bench.send(
        base.Axis(PAD, "ABS_RZ", 1.0),  # R2: focus far
        base.Axis(PAD, "ABS_Z", 1.0),  # L2 too: they cancel out
        base.Axis(PAD, "ABS_RZ", -1.0),  # R2 released: near only
    )

    assert bench.only() == [Speed(Axis.FOCUS, 0.4), Speed(Axis.FOCUS, 0.0), Speed(Axis.FOCUS, -0.4)]


async def test_speed_button_while_held():
    zoom_buttons = Profile.from_dict(
        {
            "id": "zoom-buttons",
            "buttons": {"BTN_TL2": {"action": "speed", "axis": "zoom", "value": -0.5}},
        }
    )
    bench = await plugged(profile=zoom_buttons)
    await bench.send(
        base.Button(PAD, "BTN_TL2", True),
        base.Button(PAD, "BTN_TL2", False),
    )

    assert bench.only() == [Speed(Axis.ZOOM, -0.5), Speed(Axis.ZOOM, 0.0)]


async def test_short_press_recalls_the_preset():
    bench = await plugged()
    await bench.send(base.Button(PAD, "BTN_EAST", True), base.Button(PAD, "BTN_EAST", False))

    assert bench.only() == [PresetRecall(2)]


async def test_long_press_stores_the_preset_once():
    bench = await plugged()
    await bench.send(base.Button(PAD, "BTN_SOUTH", True))
    await asyncio.sleep(0.1)
    await bench.send(base.Button(PAD, "BTN_SOUTH", False))

    assert bench.only() == [PresetStore(1)]  # and no recall on release


async def test_long_press_does_nothing_when_storing_is_disabled(caplog):
    bench = await plugged(allow_store=False)
    await bench.send(base.Button(PAD, "BTN_SOUTH", True))
    await asyncio.sleep(0.1)
    await bench.send(base.Button(PAD, "BTN_SOUTH", False))
    await bench.send(base.Button(PAD, "BTN_SOUTH", True), base.Button(PAD, "BTN_SOUTH", False))

    assert bench.only() == [PresetRecall(1)]  # the short press still recalls
    assert "storing presets is disabled" in caplog.text


async def test_other_buttons():
    bench = await plugged()
    for code in ("BTN_TL", "BTN_TR", "BTN_START", "BTN_THUMBR", "BTN_THUMBL", "BTN_MODE"):
        await bench.send(base.Button(PAD, code, True), base.Button(PAD, code, False))

    assert bench.only() == [
        SelectSource("previous"),
        SelectSource("next"),
        AutoFocus(True),
        AutoFocus(False),
    ]  # Options (BTN_START) and PS (BTN_MODE): no function by default


async def test_stop_button_when_a_profile_has_one():
    with_stop = Profile.from_dict({"id": "with-stop", "buttons": {"BTN_START": {"action": "stop"}}})
    bench = await plugged(profile=with_stop)
    await bench.send(base.Button(PAD, "BTN_START", True), base.Button(PAD, "BTN_START", False))

    assert bench.only() == [Stop()]


async def test_lost_device_cancels_a_long_press_and_reaches_the_controller():
    bench = await plugged()
    await bench.send(base.Axis(PAD, "ABS_X", 1.0), base.Button(PAD, "BTN_SOUTH", True))
    await bench.send(base.DeviceLost(PAD))
    await asyncio.sleep(0.1)

    assert bench.lost == [PAD]
    assert bench.only() == [Speed(Axis.PAN, 1.0)]  # no preset stored after the loss
    await bench.send(base.Axis(PAD, "ABS_X", 0.0))  # events of a lost device: ignored
    assert bench.only() == [Speed(Axis.PAN, 1.0)]


async def test_plugged_again_starts_from_a_clean_state():
    bench = await plugged()
    await bench.send(base.Axis(PAD, "ABS_X", 1.0), base.DeviceLost(PAD))
    await bench.send(base.DeviceAdded(PAD, DS4), base.Axis(PAD, "ABS_X", 1.0))

    assert bench.only() == [Speed(Axis.PAN, 1.0), Speed(Axis.PAN, 1.0)]


async def test_device_without_profile_is_ignored(caplog):
    bench = Bench()
    other = "evdev:045e:028e:usb-1"
    await bench.send(
        base.DeviceAdded(other, base.DeviceInfo("Xbox pad", 0x045E, 0x028E, "gamepad")),
        base.Axis(other, "ABS_X", 1.0),
    )

    assert bench.actions == []
    assert "no profile" in caplog.text


async def test_d_pad_switches_sources_once_per_push():
    bench = await plugged()
    await bench.send(
        base.Axis(PAD, "ABS_HAT0X", 1.0),  # right
        base.Axis(PAD, "ABS_HAT0X", 1.0),  # still held: nothing more
        base.Axis(PAD, "ABS_HAT0X", 0.0),
        base.Axis(PAD, "ABS_HAT0X", -1.0),  # left
        base.Axis(PAD, "ABS_HAT0X", 0.0),
    )

    assert bench.only() == [SelectSource("next"), SelectSource("previous")]


async def test_d_pad_up_down_inverted():
    up_down = Profile.from_dict(
        {"id": "ud", "axes": {"ABS_HAT0Y": {"action": "select_source", "invert": True}}}
    )
    bench = await plugged(profile=up_down)
    await bench.send(base.Axis(PAD, "ABS_HAT0Y", -1.0), base.Axis(PAD, "ABS_HAT0Y", 0.0))

    assert bench.only() == [SelectSource("next")]  # up (-1, inverted) = next


def test_rumble_settings():
    profile = Profile.from_dict({"id": "r", "rumble": {"preset_store": True}})

    assert profile.rumble == Rumble(camera_error=False, preset_store=True, preset_recall=False)


def test_older_select_camera_name_is_still_read():
    """Profiles saved before ADR 0017 say "select_camera"."""
    profile = Profile.from_dict(
        {
            "id": "old",
            "axes": {"ABS_HAT0X": {"action": "select_camera"}},
            "buttons": {"BTN_TL": {"action": "select_camera", "target": "previous"}},
        }
    )
    new = Profile.from_dict(
        {
            "id": "old",
            "axes": {"ABS_HAT0X": {"action": "select_source"}},
            "buttons": {"BTN_TL": {"action": "select_source", "target": "previous"}},
        }
    )

    assert profile == new
