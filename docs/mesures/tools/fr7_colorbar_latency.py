"""Command-to-picture latency of a Sony FR7: toggle the color bars over HTTP
and time the first decoded frame that changes, on one clock (the PC).

Usage, from modules/osmiracam (needs ffmpeg with SRT; httpx2 from the workspace):
  FR7_HOST=192.168.105.111 FR7_USER=admin FR7_PASS=... \
    uv run python ../../docs/mesures/tools/fr7_colorbar_latency.py <label> [cycles]
Reads the camera's SRT listener (port FR7_SRT_PORT, 2110) as caller, decoded
by ffmpeg in low-delay mode; FR7_SRC=<url> reads another source instead, e.g.
rtsp://user:pass@<camera>/media/video1 (stream setting RTSP; TCP), or a
MediaMTX path srt://<mediamtx>:8890?mode=caller&streamid=read:fr7&latency=20000.
FR7_DECODER=<name> picks the FFmpeg decoder, e.g. h264_v4l2m2m to decode on a
Pi 4 like osmiracam-player (default: FFmpeg's).
Only sends ColorBar=on/off (left off at the end).
Results: docs/mesures/2026-12-01-sony-fr7-cgi.md.
"""

import asyncio
import os
import statistics
import subprocess
import sys
import threading
import time

import httpx2

HOST = os.environ.get("FR7_HOST", "192.168.105.111")
SRT_PORT = int(os.environ.get("FR7_SRT_PORT", "2110"))
SRC = os.environ.get("FR7_SRC") or f"srt://{HOST}:{SRT_PORT}?mode=caller&latency=20000"
DECODER = os.environ.get("FR7_DECODER", "")
W, H = 64, 36
FRAME = W * H
LABEL = sys.argv[1] if len(sys.argv) > 1 else "run"
CYCLES = int(sys.argv[2]) if len(sys.argv) > 2 else 10

frames: list[tuple[float, float]] = []  # (arrival time, mean luma)
lock = threading.Lock()


def reader(proc: subprocess.Popen[bytes]) -> None:
    assert proc.stdout is not None
    while True:
        data = proc.stdout.read(FRAME)
        if len(data) < FRAME:
            return
        now = time.monotonic()
        with lock:
            frames.append((now, sum(data) / FRAME))


async def main() -> None:
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-fflags", "nobuffer", "-flags", "low_delay", "-threads", "1",
        "-probesize", "32768", "-analyzeduration", "0",
        *(["-rtsp_transport", "tcp"] if SRC.startswith("rtsp") else []),
        *(["-c:v", DECODER] if DECODER else []),
        "-i", SRC,
        "-vf", f"scale={W}:{H},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-",
    ]  # fmt: skip
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    threading.Thread(target=reader, args=(proc,), daemon=True).start()
    auth = httpx2.DigestAuth(os.environ["FR7_USER"], os.environ["FR7_PASS"])
    async with httpx2.AsyncClient(
        base_url=f"http://{HOST}", auth=auth, headers={"Referer": f"http://{HOST}/"},
        trust_env=False, timeout=3,
    ) as http:  # fmt: skip

        async def bars(on: bool) -> tuple[float, float]:
            sent = time.monotonic()
            r = await http.get("/command/camera.cgi", params={"ColorBar": "on" if on else "off"})
            r.raise_for_status()
            return sent, time.monotonic()

        await bars(False)
        await asyncio.sleep(3)  # stream up, black
        with lock:
            if not frames:
                sys.exit("no frame received")
        results: list[tuple[str, float, float]] = []
        for i in range(CYCLES * 2):
            on = i % 2 == 0
            with lock:
                before = statistics.mean(v for _, v in frames[-10:])
            sent, acked = await bars(on)
            await asyncio.sleep(1.5)
            with lock:
                after = statistics.mean(v for _, v in frames[-5:])
                threshold = (before + after) / 2
                hit = next(
                    (t for t, v in frames if t > sent and (v > threshold) == (after > before)),
                    None,
                )
            if hit is None or abs(after - before) < 10:
                print(f"{'on ' if on else 'off'}: no change seen ({before:.0f} -> {after:.0f})")
                continue
            results.append(("on" if on else "off", (hit - sent) * 1000, (acked - sent) * 1000))
            print(
                f"{'on ' if on else 'off'}: {(hit - sent) * 1000:6.0f} ms after the command "
                f"(HTTP answer {(acked - sent) * 1000:4.0f} ms; luma {before:.0f} -> {after:.0f})"
            )
        await bars(False)
    proc.terminate()
    lat = [r[1] for r in results]
    if lat:
        n = len(frames)
        span = frames[-1][0] - frames[0][0]
        print(
            f"\n{LABEL}: n={len(lat)} median {statistics.median(lat):.0f} ms, "
            f"min {min(lat):.0f}, max {max(lat):.0f}, "
            f"HTTP median {statistics.median(r[2] for r in results):.0f} ms, "
            f"{n / span:.1f} fps received"
        )


asyncio.run(main())
