"""osmiracam-ptz: try a camera driver from any computer, without Core or Pi.

    uv run osmiracam-ptz --host 192.168.105.51 move 0.3 0 --duration 1
    uv run osmiracam-ptz --host 192.168.105.51 -v zoom -0.5
    uv run osmiracam-ptz --host 192.168.105.51 preset recall 1
    uv run osmiracam-ptz catalog

Safety: a move lasts --duration seconds, then a stop is always sent (Ctrl+C
included). -v logs every command with its duration (command latency).
Exit code 1 when the camera refused or missed a command.
"""

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Sequence

from osmiracam_agent.control import drivers
from osmiracam_agent.control.actions import Axis
from osmiracam_agent.control.drivers.base import CameraDriver, ControlParams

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

    sub.add_parser("catalog", help="list the drivers and their options")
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
    return p


async def run(args: argparse.Namespace) -> int:
    if args.command == "catalog":
        print(json.dumps(drivers.catalog(), indent=2))
        return 0
    params = ControlParams(
        driver=args.driver,
        host=args.host,
        port=args.port,
        username=args.user,
        password=args.password,
        options=dict(args.option),
    )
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
