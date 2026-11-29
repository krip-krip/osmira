"""Measure PTZ command -> mechanical motion -> picture motion, on one clock.

Usage: [CAM=ip] [SRC=url] [FMT=ffmpeg-format] python3 ptz_latency_probe.py [trials] [speed_code] [out.json]
Then: python3 ptz_latency_xcorr.py out.json
Needs ffmpeg and numpy. Moves the camera (pan out and back) for each trial.
Sends only #PTS speed/stop and #APC position queries (no preset command).
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

import numpy as np

CAM = os.environ.get("CAM", "192.168.105.51")
SRT = os.environ.get("SRC", "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1&latency=20000")
FMT = os.environ.get("FMT", "")
W, H = 160, 90
GAP = 0.040  # camera minimum gap between commands

lock = threading.Lock()
last_cmd = 0.0


def cmd(c: str) -> tuple[float, float, str]:
    global last_cmd
    with lock:
        wait = last_cmd + GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        t0 = time.monotonic()
        url = f"http://{CAM}/cgi-bin/aw_ptz?cmd=%23{c}&res=1"
        with urllib.request.urlopen(url, timeout=1) as r:
            body = r.read().decode().strip()
        t1 = time.monotonic()
        last_cmd = t1
        return t0, t1, body


frames: list[tuple[float, float]] = []  # (arrival time, mean abs diff)
stop_video = threading.Event()


def video() -> None:
    p = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-fflags", "nobuffer", "-flags", "low_delay", "-probesize", "200000",
         "-analyzeduration", "0", "-threads", "1", *(["-f", FMT] if FMT else []), "-i", SRT,
         "-an", "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "pipe:1"],
        stdout=subprocess.PIPE, bufsize=0,
    )
    size = W * H
    prev = None
    buf = b""
    while not stop_video.is_set():
        chunk = p.stdout.read(size - len(buf))
        if not chunk:
            break
        buf += chunk
        if len(buf) < size:
            continue
        t = time.monotonic()
        img = np.frombuffer(buf, np.uint8).astype(np.int16)
        buf = b""
        if prev is not None:
            frames.append((t, float(np.abs(img - prev).mean())))
        prev = img
    p.kill()


def position() -> tuple[float, str]:
    t0, t1, body = cmd("APC")
    return (t0 + t1) / 2, body


def run_move(code: str, duration: float) -> dict:
    p0 = position()[1]
    t_send, t_ack, ack = cmd(f"PTS{code}50")
    t_mech = None
    polls = []
    while time.monotonic() < t_send + duration:
        t, pos = position()
        polls.append((t, pos))
        if t_mech is None and pos != p0:
            t_mech = t
    s_send, s_ack, _ = cmd("PTS5050")
    t_still = None
    prev = None
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        t, pos = position()
        polls.append((t, pos))
        if prev is not None and pos == prev and t_still is None:
            t_still = t
        prev = pos
    return {"code": code, "send": t_send, "ack": t_ack, "answer": ack, "mech": t_mech,
            "stop_send": s_send, "stop_ack": s_ack, "still": t_still, "polls": polls}


def main() -> None:
    trials = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    speed = int(sys.argv[2]) if len(sys.argv) > 2 else 65
    th = threading.Thread(target=video, daemon=True)
    th.start()
    time.sleep(4)  # let the stream settle
    results = []
    try:
        for i in range(trials):
            for code in (f"{speed:02d}", f"{100 - speed:02d}"):  # out, then back
                time.sleep(2.0)
                results.append(run_move(code, 1.0))
                print(f"trial {i + 1} pan {code} done", flush=True)
    finally:
        cmd("PTS5050")
        time.sleep(2.0)
        stop_video.set()
    out = {"frames": frames, "moves": results, "final": position()[1]}
    path = sys.argv[3] if len(sys.argv) > 3 else "latency_probe.json"
    with open(path, "w") as f:
        json.dump(out, f)
    print("saved", path, "frames", len(frames), "final position", out["final"])


if __name__ == "__main__":
    main()
