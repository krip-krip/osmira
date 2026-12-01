# FR7 in SRT/H.264 through MediaMTX: command-to-picture latency (2026-12-01)

The FR7 source of the bench went from RTSP/H.265 pulled by MediaMTX to
SRT/H.264, now that the player decodes H.264
([ADR 0020](../decisions/0020-h264-decoding.md)). Question: is it better or
worse for the Pi?

## Set-up

- FR7: stream setting **SRT-Listener** (port 2110, `SrtPeerLatency` 20 ms),
  codec 1 **H.264 High**, 1080p**25** (output left in 1080i50), 16 Mb/s CBR,
  one I-frame per second.
- MediaMTX v1.21.4 (the MediaMTX PC): runtime path `fr7` (API), source
  `srt://<FR7>:2110?latency=20`. The camera's listener takes **one client
  only**: while MediaMTX pulls it, nothing else can read the camera directly.
- Method B of `2026-12-01-sony-fr7-cgi.md`: `ColorBar=on/off` over HTTP,
  10 cycles (n=20), time of the first decoded frame whose mean luma crosses
  the middle. Tool `tools/fr7_colorbar_latency.py`, new option
  `FR7_DECODER`.

## Results

| Chain (all 1080p25) | Read by | Median | Min–max |
|---|---|---|---|
| SRT H.264 → MediaMTX, pull **without** `latency` (default) → SRT 20 ms | PC | **538 ms** | 469–839 |
| **SRT H.264 → MediaMTX, pull `?latency=20`** → SRT 20 ms | PC | **407 ms** | 380–453 |
| same, decoded on the Pi by FFmpeg in software | Pi | 507 ms | 399–560 |
| same, decoded on the Pi by `h264_v4l2m2m` through the FFmpeg CLI | Pi | not usable (17–1441 ms, 22.6 fps: the CLI copy and scaling fall behind) | |
| RTSP H.265 Main (TCP) → MediaMTX → SRT 20 ms (the previous chain) | PC | **375 ms** | 350–447 |
| reference: SRT H.264 read directly from the camera (earlier today) | PC | 348 ms | 313–388 |

## What it means

- **A pulled SRT source needs `?latency=20` in MediaMTX**: without it the
  pull uses the default SRT latency and the chain is ~130 ms slower. With it,
  MediaMTX adds ~60 ms over reading the camera directly, as with RTSP
  (+50–67 ms).
- On the PC, RTSP/H.265 through MediaMTX is **~30 ms faster** than SRT/H.264
  (375 vs 407 ms). On the Pi the gap grows: the H.264 decoder holds 1–2
  frames (~40 ms) where HEVC holds none (~5 ms), so the previous chain should
  be **~60–70 ms better on the Pi**.
- SRT/H.264 is simpler (no camera credentials in MediaMTX, no RTSP), but
  costs latency and takes the node's only H.264 decode (ADR 0020).
- The setting that matters most is still the frame rate: 50 fps saves
  ~110 ms on the FR7, but needs the camera output in 1080p (affects SDI;
  left in 1080i on purpose).
- Measuring on the Pi itself needs another method (the player's own frame
  times, or a photo of both screens): the FFmpeg CLI on the Pi is too slow
  to time frames.

The FR7 was put back to SRT-Listener/H.264 after the RTSP/H.265 run, and
MediaMTX's `fr7` path to `srt://<FR7>:2110?latency=20`; bars left off.
