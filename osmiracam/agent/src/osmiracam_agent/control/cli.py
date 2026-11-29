"""osmiracam-ptz: try a camera driver from any computer, without Core or Pi.

    uv run osmiracam-ptz --host 192.168.105.51 move 0.3 0 --duration 1
    uv run osmiracam-ptz --host 192.168.105.51 -v zoom -0.5
    uv run osmiracam-ptz --host 192.168.105.51 preset recall 1
    uv run osmiracam-ptz catalog
    uv run osmiracam-ptz inputs      # gamepads seen by this computer
    uv run osmiracam-ptz monitor     # their events, live (Ctrl+C to quit)
    uv run osmiracam-ptz --host 192.168.105.51 drive   # drive with a gamepad
    uv run osmiracam-ptz profile > p.json             # built-in profile, to edit
    uv run osmiracam-ptz --definition my_driver.json --host 192.168.105.51 stop
                                     # try a declarative driver before saving it in the Core

drive: built-in profile (or --profile file.json); a long press on a preset
button does NOT store the preset unless --allow-store is given (it would
overwrite the preset on the camera).

Safety: a move lasts --duration seconds, then a stop is always sent (Ctrl+C
included). -v logs every command with its duration (command latency).
Exit code 1 when the camera refused or missed a command.
"""

import argparse
import asyncio
import glob
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from osmiracam_agent.control import controllers, drivers, inputs, profiles
from osmiracam_agent.control.actions import Action, Axis, SelectSource, Speed
from osmiracam_agent.control.catalog import build_catalog
from osmiracam_agent.control.controller import Controller
from osmiracam_agent.control.drivers.base import CameraDriver, ControlParams
from osmiracam_agent.control.drivers.definition import parse as parse_definition
from osmiracam_agent.control.feedback import Feedback
from osmiracam_agent.control.mapping import Mapper, Profile, ProfileError

STOP_TIMEOUT_S = 3.0


def _option(text: str) -> tuple[str, object]:
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise argparse.ArgumentTypeError(f"expected key=value, got {text!r}")
    for convert in (int, float):
        try:
            return key, convert(value)
        except ValueError:
            pass
    return key, {"true": True, "false": False}.get(value.lower(), value)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="osmiracam-ptz", description="Try a PTZ camera driver.")
    p.add_argument("--driver", default="panasonic_aw", help="driver name (see: catalog)")
    p.add_argument(
        "--definition",
        type=Path,
        metavar="FILE.json",
        help="declarative driver to try (JSON, ADR 0018) instead of a built-in one",
    )
    p.add_argument("--host", help="camera address")
    p.add_argument("--port", type=int)
    p.add_argument("--user")
    p.add_argument("--password")
    p.add_argument(
        "--option",
        type=_option,
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="driver option, repeatable (e.g. min_interval_ms=40)",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="log every command")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("catalog", help="list the drivers, input types and gamepad models")
    sub.add_parser("inputs", help="list the input devices and whether they are used")
    sub.add_parser("monitor", help="show the gamepad events live (Ctrl+C to quit)")
    sub.add_parser("profile", help="print the built-in gamepad profile (JSON, to edit)")
    sub.add_parser("stop", help="stop every axis")
    move = sub.add_parser("move", help="pan/tilt at a speed (-1..1), then stop")
    move.add_argument("pan", type=float)
    move.add_argument("tilt", type=float)
    moves = [move]
    for name in ("zoom", "focus"):
        axis = sub.add_parser(name, help=f"{name} at a speed (-1..1), then stop")
        axis.add_argument("speed", type=float)
        moves.append(axis)
    for command in moves:
        command.add_argument("--duration", type=float, default=0.5, help="seconds (0.5)")
    preset = sub.add_parser("preset", help="recall or store a preset")
    preset.add_argument("action", choices=("recall", "store"))
    preset.add_argument("number", type=int)
    autofocus = sub.add_parser("autofocus", help="focus mode")
    autofocus.add_argument("state", choices=("on", "off"))
    drive = sub.add_parser("drive", help="drive the camera with a gamepad (Ctrl+C to quit)")
    drive.add_argument("--profile", type=Path, help="profile JSON file (default: built-in)")
    drive.add_argument(
        "--allow-store",
        action="store_true",
        help="a long press on a preset button stores it (overwrites the camera's preset)",
    )
    drive.add_argument(
        "--no-feedback", action="store_true", help="leave the light bar and the rumble alone"
    )
    drive.add_argument(
        "--rumble", action="store_true", help="vibrate on every event, whatever the profile says"
    )
    return p


async def run(args: argparse.Namespace) -> int:
    if args.command == "catalog":
        print(json.dumps(build_catalog(), indent=2, ensure_ascii=False))
        return 0
    if args.command == "inputs":
        return list_inputs()
    if args.command == "monitor":
        return await monitor()
    if args.command == "profile":
        print(json.dumps(profiles.DS4_DEFAULT, indent=2))
        return 0
    definition = None
    if args.definition is not None:
        try:
            definition = json.loads(args.definition.read_text())
            parse_definition(definition)
        except (OSError, ValueError) as exc:  # unreadable, not JSON, or not valid
            print(f"osmiracam-ptz: {args.definition}: {exc}", file=sys.stderr)
            return 2
    params = ControlParams(
        driver=definition["name"] if definition else args.driver,
        host=args.host,
        port=args.port,
        username=args.user,
        password=args.password,
        options=dict(args.option),
        definition=definition,
    )
    if args.command == "drive":
        return await drive(params, args.profile, args.allow_store, feedback=not args.no_feedback)
    try:
        driver = drivers.create(params)
    except (drivers.UnknownDriver, ValueError) as exc:
        print(f"osmiracam-ptz: {exc}", file=sys.stderr)
        return 2
    driver.start()
    stopped = True
    moving = args.command in ("move", "zoom", "focus", "stop")
    try:
        await _do(driver, args)
    finally:
        # Always stop after a move, even on Ctrl+C or an error.
        if moving:
            stopped = await driver.stop(STOP_TIMEOUT_S)
        await driver.close(STOP_TIMEOUT_S, stop=False)
    if not stopped:
        print("osmiracam-ptz: stop NOT confirmed by the camera", file=sys.stderr)
    if driver.error_count or not stopped:
        print(f"osmiracam-ptz: {driver.error_count} failed attempt(s)", file=sys.stderr)
        return 1
    return 0


async def _do(driver: CameraDriver, args: argparse.Namespace) -> None:
    match args.command:
        case "move":
            driver.set_speeds({Axis.PAN: args.pan, Axis.TILT: args.tilt})
            await asyncio.sleep(args.duration)
        case "zoom":
            driver.set_speeds({Axis.ZOOM: args.speed})
            await asyncio.sleep(args.duration)
        case "focus":
            driver.set_speeds({Axis.FOCUS: args.speed})
            await asyncio.sleep(args.duration)
        case "preset":
            if args.action == "recall":
                driver.preset_recall(args.number)
            else:
                driver.preset_store(args.number)
            await driver.flush(STOP_TIMEOUT_S)
        case "autofocus":
            driver.autofocus(args.state == "on")
            await driver.flush(STOP_TIMEOUT_S)
        case "stop":
            pass  # the stop is sent on the way out


# --- drive with a gamepad -------------------------------------------------------

CAMERA = "camera"  # the only camera of the tool


def load_profiles(path: Path | None) -> list[Profile]:
    if path is None:
        return profiles.builtin()
    return [Profile.from_dict(json.loads(path.read_text(encoding="utf-8")))]


def describe(action: Action) -> str:
    match action:
        case Speed(axis=axis, value=value):
            return f"{axis.value:<5} {value:+.2f}"
        case SelectSource(target=target):
            return f"select camera {target} (ignored: one camera only)"
        case _:
            fields = " ".join(f"{k}={v}" for k, v in vars(action).items())
            return f"{type(action).__name__} {fields}".strip()


async def drive(
    params: ControlParams,
    profile_path: Path | None,
    allow_store: bool,
    input_module: inputs.base.InputModule | None = None,
    feedback: bool = True,
    rumble: bool = False,
) -> int:
    """Gamepad → mapping → controller → camera, until Ctrl+C. The camera is
    stopped at start (a previous run may have crashed) and on the way out.
    Feedback: light bar (blue = ready, blinking orange = camera in error) and,
    if the profile asks for it (or `rumble`), rumble (preset recalled or
    stored, camera error)."""
    try:
        loaded = load_profiles(profile_path)
    except (OSError, ValueError) as exc:  # ProfileError and bad JSON are ValueErrors
        kind = "profile" if isinstance(exc, ProfileError) else "cannot read the profile"
        print(f"osmiracam-ptz: {kind}: {exc}", file=sys.stderr)
        return 2
    controller = Controller(create_driver=drivers.create)
    await controller.set_cameras({CAMERA: params})
    if controller.driver(CAMERA) is None:
        print(f"osmiracam-ptz: cannot drive with {params.driver!r} (see the log)", file=sys.stderr)
        return 2
    await controller.set_target(CAMERA)
    if allow_store:
        print("WARNING: long press on a preset button STORES it (overwrites the camera's preset)")
    else:
        print("presets: short press = recall; storing is disabled (--allow-store to enable)")
    print(f"profiles: {', '.join(p.id for p in loaded)}; waiting for gamepads (Ctrl+C to quit)")

    module = input_module if input_module is not None else _evdev()
    mapper: Mapper | None = None

    def wants_rumble(source: str, pulse: inputs.base.Pulse) -> bool:
        profile = mapper.profile(source) if mapper is not None else None
        return rumble or (profile is not None and profile.rumble.wanted(pulse))

    operator = Feedback(controller, module, rumble=wants_rumble) if feedback else None

    async def emit(source: str, action: Action) -> None:
        print(f"  {describe(action)}")
        await controller.handle(source, action)
        if operator is not None:
            await operator.on_action(source, action)

    async def lost(source: str) -> None:
        await controller.device_lost(source)

    mapper = Mapper(loaded, emit, lost, allow_store=allow_store)

    async def on_event(event: inputs.base.InputEvent) -> None:
        if isinstance(event, inputs.base.DeviceLost) and not event.closed:
            print(f"- {event.source} lost: stop")
        if operator is not None:
            await operator.on_event(event)
        await mapper.handle(event)

    refresher = asyncio.create_task(operator.run()) if operator is not None else None
    # The start-up stop is sent first by the driver (priority); gamepads are
    # read meanwhile, so that they show the camera state from the start.
    starting = asyncio.create_task(controller.start())
    await asyncio.sleep(0)  # let start() queue the stop before the first gamepad event
    try:
        await module.run(on_event)
    finally:
        for task in (refresher, starting):
            if task is not None:
                task.cancel()
        await controller.close()  # stop confirmed (or logged), then close
    return 0


def _evdev() -> inputs.base.InputModule:
    from osmiracam_agent.control.inputs.linux_evdev import EvdevInput

    return EvdevInput()


# --- input devices --------------------------------------------------------------

NO_ACCESS = (
    "no input device readable: add your user to the 'input' group "
    "(sudo usermod -aG input $USER), then log in again"
)


def list_inputs(device_dir: str = "/dev/input") -> int:
    from osmiracam_agent.control.inputs import linux_evdev

    paths = sorted(linux_evdev.evdev.list_devices(device_dir))
    if not paths:
        print(NO_ACCESS if glob.glob(f"{device_dir}/event*") else "no input device")
        return 1
    for path in paths:
        try:
            device = linux_evdev.evdev.InputDevice(path)
        except OSError as exc:
            print(f"{path}  cannot open: {exc}")
            continue
        verdict = linux_evdev.classify(device)
        info = device.info
        usb_id = f"{info.vendor:04x}:{info.product:04x}"
        model = controllers.model_for(usb_id)
        used = "USED   " if verdict.kind else "ignored"
        detail = model.label if model and verdict.kind else verdict.reason
        print(f"{path}  {used}  {usb_id}  {device.name!r}  ({detail})")
        device.close()
    return 0


async def monitor() -> int:
    from osmiracam_agent.control.inputs import linux_evdev

    if not linux_evdev.evdev.list_devices():
        print(NO_ACCESS if glob.glob("/dev/input/event*") else "no input device")
        return 1
    models: dict[str, controllers.GamepadModel | None] = {}

    async def show(event: inputs.base.InputEvent) -> None:
        match event:
            case inputs.base.DeviceAdded(source=source, info=info):
                models[source] = controllers.model_for(info.usb_id)
                model = models[source]
                print(f"+ {info.name} ({info.usb_id}, {model.label if model else 'unknown model'})")
            case inputs.base.DeviceLost(source=source):
                print(f"- {source} lost")
            case inputs.base.Axis(source=source, code=code, value=value):
                print(f"  {code:<10} {value:+.2f}  {_label(models.get(source), code)}")
            case inputs.base.Button(source=source, code=code, pressed=pressed):
                state = "down" if pressed else "up"
                print(f"  {code:<10} {state:<5}  {_label(models.get(source), code)}")

    print("waiting for gamepads (Ctrl+C to quit)")
    await linux_evdev.EvdevInput().run(show)
    return 0


def _label(model: controllers.GamepadModel | None, code: str) -> str:
    control = model.control(code) if model else None
    return control.label if control else ""


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("asyncio", "httpx2", "httpcore2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:  # the stop was already sent on the way out
        print("osmiracam-ptz: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
