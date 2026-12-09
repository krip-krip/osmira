"""PTZ command -> head motion -> picture motion of a Canon CR-N camera, on one clock.

Usage, from modules/osmiracam (needs ffmpeg; httpx2 from the workspace, numpy added):
  CANON_HOST=192.168.100.1 CANON_USER=admin CANON_PASS=... \
    uv run --with numpy python ../../docs/mesures/tools/canon_latency_probe.py \
    <label> [trials] [speed]

- CANON_OUT=<file.json>: also write the raw data (frames, polls, commands);
- video: CANON_SRC=<url>, default the RTSP main stream
  rtsp://<user>:<pass>@<host>:554/rtpstream/config1 (TCP); any ffmpeg URL works,
  e.g. srt://<host>:<port>?mode=caller&latency=20000 or a MediaMTX path.
  CANON_RTSP_TRANSPORT=udp reads RTSP over UDP.
  CANON_DECODER=<name> picks the FFmpeg decoder (default: FFmpeg's);
- control: WebView HTTP API (docs/drivers/Canon_CR-N300.md), Digest auth.
  Sends only pan=left|right|stop with pan.speed.dir (speed in 1/100 deg/s,
  default 1500) and reads c.1.pan; no preset, no setting. Each trial pans
  out for 1 s, stops, then back for 1 s: the camera ends where it started.

Method (docs/mesures/protocol-ptz-to-picture-latency.md): the head speed
from the position polls is cross-correlated with the mean frame difference
of the decoded picture (160x90 grey); the best shift is the lag from head
motion to picture on this machine. Also prints the HTTP answer time and the
mechanical start (first changed position after the command).
"""

import json
import os
import statistics
import subprocess
import sys
import threading
import time

import httpx2
import numpy as np

HOST = os.environ.get("CANON_HOST", "192.168.100.1")
USER = os.environ.get("CANON_USER", "")
PASS = os.environ.get("CANON_PASS", "")
SRC = os.environ.get("CANON_SRC") or f"rtsp://{USER}:{PASS}@{HOST}:554/rtpstream/config1"
DECODER = os.environ.get("CANON_DECODER", "")
LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
TRIALS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
SPEED = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
W, H = 160, 90
FRAME = W * H

http = httpx2.Client(
    base_url=f"http://{HOST}/-wvhttp-01-/",
    auth=httpx2.DigestAuth(USER, PASS) if USER else None,
    timeout=2,
    trust_env=False,
)
frames: list[
    tuple[float, float]
] = []  # (arrival time, mean abs difference with the previous frame)
polls: list[tuple[float, int]] = []  # (time of the answer, pan)
commands: list[tuple[float, float]] = []  # (move sent, stop sent)
lock = threading.Lock()
moving = threading.Event()
done = threading.Event()


def control(**params: object) -> tuple[float, float]:
    """control.cgi with dotted names (pan_speed_dir -> pan.speed.dir); (sent, answered)."""
    sent = time.monotonic()
    r = http.get("control.cgi", params={k.replace("_", "."): v for k, v in params.items()})
    r.raise_for_status()
    return sent, time.monotonic()


def pan() -> int:
    r = http.get("info.cgi", params={"item": "c.1.pan"})
    for line in r.text.splitlines():
        if line.startswith("c.1.pan:="):
            return int(line.split(":=", 1)[1])
    raise RuntimeError(f"no c.1.pan in {r.text[:200]!r}")


def video() -> None:
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay"]
    if SRC.startswith("rtsp://"):
        cmd += ["-rtsp_transport", os.environ.get("CANON_RTSP_TRANSPORT", "tcp")]
    if DECODER:
        cmd += ["-c:v", DECODER]
    cmd += ["-i", SRC, "-an", "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    assert proc.stdout is not None
    previous = None
    while not done.is_set():
        data = proc.stdout.read(FRAME)
        if len(data) < FRAME:
            break
        now = time.monotonic()
        current = np.frombuffer(data, np.uint8).astype(np.int16)
        if previous is not None:
            with lock:
                frames.append((now, float(np.abs(current - previous).mean())))
        previous = current
    proc.kill()


def poller() -> None:
    while not done.is_set():
        if not moving.is_set():
            time.sleep(0.01)
            continue
        value = pan()
        with lock:
            polls.append((time.monotonic(), value))


def move(direction: str) -> dict[str, float]:
    start = pan()
    moving.set()
    sent, acked = control(pan=direction, pan_speed_dir=SPEED)
    time.sleep(1.0)
    stop_sent, stop_acked = control(pan="stop")
    commands.append((sent, stop_sent))
    time.sleep(0.8)
    moving.clear()
    with lock:
        after = [(t, p) for t, p in polls if t > sent]
    first = next((t for t, p in after if p != start), None)
    return {
        "ack_ms": (acked - sent) * 1000,
        "stop_ack_ms": (stop_acked - stop_sent) * 1000,
        "start_ms": (first - sent) * 1000 if first else float("nan"),
    }


def command_lag() -> tuple[float, float, list[float], list[float]]:
    """Command -> picture: best shift (ms) of picture motion behind the commanded
    profile (moving from each command to its stop), its correlation, and per
    move the delay of the first and last moving frames (motion above the still
    picture's level + half the moving level)."""
    with lock:
        f = np.array(frames, float)
        moves = list(commands)
    grid = np.arange(moves[0][0] - 0.5, moves[-1][1] + 0.5, 0.005)
    wanted = np.zeros_like(grid)
    for start, stop in moves:
        wanted[(grid >= start) & (grid < stop)] = 1.0
    best = (-1.0, 0.0)
    for shift in np.arange(0, 1.5, 0.005):
        motion = np.interp(grid + shift, f[:, 0], f[:, 1])
        c = float(np.corrcoef(wanted, motion)[0, 1])
        if c > best[0]:
            best = (c, shift)
    starts, stops = [], []
    for start, stop in moves:
        still = f[(f[:, 0] > start - 0.4) & (f[:, 0] < start), 1]
        run = f[(f[:, 0] > start + 0.6) & (f[:, 0] < stop), 1]
        if len(still) == 0 or len(run) == 0:
            continue
        level = still.mean() + (run.mean() - still.mean()) / 2
        after = f[f[:, 0] > start]
        first = after[after[:, 1] > level]
        if len(first):
            starts.append((first[0, 0] - start) * 1000)
        tail = f[(f[:, 0] > stop) & (f[:, 0] < stop + 1.0)]
        quiet = tail[tail[:, 1] < level]
        if len(quiet):
            stops.append((quiet[0, 0] - stop) * 1000)
    return best[1] * 1000, best[0], starts, stops


def lag() -> tuple[float, float]:
    """Best shift (ms) of picture motion behind head speed, and its correlation."""
    with lock:
        p = np.array(polls, float)
        f = np.array(frames, float)
    t, pos = p[:, 0], p[:, 1]
    keep = np.diff(t) > 0
    speed = np.abs(np.diff(pos)[keep] / np.diff(t)[keep])
    ts = ((t[1:] + t[:-1]) / 2)[keep]
    grid = np.arange(ts[0], ts[-1], 0.005)
    v = np.interp(grid, ts, speed)
    best = (-1.0, 0.0)
    for shift in np.arange(0, 1.5, 0.005):
        motion = np.interp(grid + shift, f[:, 0], f[:, 1])
        c = float(np.corrcoef(v, motion)[0, 1])
        if c > best[0]:
            best = (c, shift)
    return best[1] * 1000, best[0]


def main() -> None:
    threading.Thread(target=video, daemon=True).start()
    threading.Thread(target=poller, daemon=True).start()
    deadline = time.monotonic() + 15
    while len(frames) < 50:
        if time.monotonic() > deadline:
            sys.exit(f"no video from {SRC.replace(PASS, '***') if PASS else SRC}")
        time.sleep(0.1)
    # The first frames come in a burst (stream buffered at connection): wait
    # until the picture flows at its own pace, then measure from a clean start.
    time.sleep(3)
    with lock:
        frames.clear()
    time.sleep(2)
    with lock:
        fps = len(frames) / (frames[-1][0] - frames[0][0])
    print(f"{LABEL}: video {fps:.1f} fps, speed {SPEED / 100:.1f} deg/s, {TRIALS} trials")
    results = []
    try:
        for _ in range(TRIALS):
            for direction in ("right", "left"):
                results.append(move(direction))
                time.sleep(0.5)
    finally:
        control(pan="stop")
        done.set()
    for key in ("ack_ms", "stop_ack_ms", "start_ms"):
        values = [r[key] for r in results if r[key] == r[key]]
        print(
            f"  {key}: median {statistics.median(values):.0f}, {min(values):.0f}-{max(values):.0f}"
        )
    gaps = np.diff([t for t, _ in polls])
    values = [p for _, p in polls]
    changed = sum(a != b for a, b in zip(values, values[1:], strict=False)) / max(
        1, len(values) - 1
    )
    print(
        f"  position polls: {len(polls)}, median gap {np.median(gaps) * 1000:.0f} ms, "
        f"{changed:.0%} show a new value"
    )
    shift, corr = lag()
    print(f"  head motion -> picture on this PC: {shift:.0f} ms (correlation {corr:.3f})")
    out = os.environ.get("CANON_OUT")
    if out:  # raw data, to look at the traces
        with open(out, "w") as fh:
            json.dump({"frames": frames, "polls": polls, "commands": commands}, fh)
    shift, corr, starts, stops = command_lag()
    print(f"  command -> picture (profile): {shift:.0f} ms (correlation {corr:.3f})")
    for name, values in (("move", starts), ("stop", stops)):
        if values:
            print(
                f"  {name} command -> picture follows: median {statistics.median(values):.0f} ms, "
                f"{min(values):.0f}-{max(values):.0f} ({len(values)} moves)"
            )


if __name__ == "__main__":
    main()
