# Camera comparison — latency and control protocol

Living synthesis of what was measured on each PTZ camera model, to help
choose cameras for Osmira. Each figure links to its measurement note; update
this page whenever a camera is measured again or a new model is tried.

Models so far:

| | Panasonic AW-UE150 | Sony ILME-FR7 |
|---|---|---|
| Firmware tested | V3.20 | 4.00 (latest, 2026-12-01) |
| Lens | built-in 20× | E-mount, tested with FE PZ 28-135 mm F4 G OSS (power zoom) |
| Osmira driver | `panasonic_aw` (+ declarative `panasonic_aw_http`) | `sony_cgi` |
| Protocol sheet | `docs/drivers/Panasonic_AW-HUE150.md` | `docs/drivers/Sony_ILME-FR7.md` |
| Measured | 2026-11-28 → 2026-11-30 | 2026-12-01 (camera in the dark) |

## 1. Picture latency

### How it was measured — read before comparing

Two methods were used; they do not measure exactly the same thing.

| Method | What it times | Used on | Tool |
|---|---|---|---|
| **A. Head motion → picture** | real head motion (position polled) to the picture moving, by cross-correlation; excludes the command and the mechanical start | UE150 | `tools/ptz_latency_probe.py` + `ptz_latency_xcorr.py` (`protocol-ptz-to-picture-latency.md`) |
| **B. Command → picture (color bars)** | HTTP command switching the color bars on/off to the first decoded frame that changes; **includes** the camera's handling of the command, so it is an upper bound of the picture path | FR7 | `tools/fr7_colorbar_latency.py` |

Both are read on the PC (`10.7.1.63`) with ffmpeg in low-delay mode, one
thread; the Pi's own decoding and display are **not** included in either.
Bars "on" are always faster than "off" on the FR7 (by 20–60 ms): the "on"
values are the closest to the pure picture path.

**Not yet comparable on equal terms**: the UE150 was not measured with
method B, nor the FR7 with method A (see §5).

### Best setting of each camera

| | UE150 | FR7 |
|---|---|---|
| Best stream | SRT H.265 1080p50, 16–24 Mb/s | RTSP H.264 or H.265 Main 1080p50, 8–16 Mb/s |
| **Read directly from the camera** | not measured | **~200 ms** (B; 188–226) |
| **Through MediaMTX, SRT read (the path to the Pi)** | **~350 ms** (A; 340–365 over several sessions, up to 400) | **~267 ms** (B; 229–294) |
| Camera's MJPEG preview | ~200 ms (A) | not measured |

Even though method B includes the command handling, the FR7 is about
80 ms faster than the UE150 through MediaMTX.

### Every setting measured

UE150 — method A, through MediaMTX (SRT read, latency 20 ms)
(`2026-11-29-ptz-to-picture-latency.md`, `2026-11-29-ue150-streaming-settings.md`):

| Stream | Lag |
|---|---|
| SRT H.265 1080p50, 16 384 kb/s | ~350 ms (345–400 depending on the session) |
| SRT H.265 1080p50, 20 480 kb/s | ~350 ms |
| SRT H.265 1080p50, 24 576 kb/s | ~340 ms |
| SRT H.265 1080p25, 8 192 kb/s | ~540 ms |
| SRT H.264 1080p50, 16 384 kb/s | ~400 ms |
| SRT H.264 1080p25, 10 240 kb/s | ~625 ms |
| MJPEG 320 px (camera web preview) | ~200 ms |

FR7 — method B (`2026-12-01-sony-fr7-cgi.md`), median of 16 toggles:

| Stream | Read | Median | Range |
|---|---|---|---|
| SRT H.264 1080p25 16 Mb/s | direct | 348 ms | 313–388 |
| SRT H.264 720p25 16 Mb/s | direct | 355 ms | 312–381 |
| RTSP H.264 1080p25 16 Mb/s | direct | 310 ms | 286–332 |
| RTSP H.265 Main 1080p25 16 Mb/s | direct | 332–344 ms | 288–391 |
| SRT H.264 1080p50 16 Mb/s | direct | ~230 ms | 197–291 (last values spoiled) |
| **RTSP H.264 1080p50 16 Mb/s** | direct | **200 ms** | 188–226 |
| RTSP H.264 1080p50 8 Mb/s | direct | 196 ms | 179–218 |
| RTSP H.264 1080p50 32 Mb/s | direct | 225 ms | 177–281 |
| RTSP H.264 1080p50, I-frame every 50 frames | direct | 201 ms | 174–222 |
| RTSP H.265 Main 1080p50 16 Mb/s | direct | 209–219 ms | 178–268 |
| **RTSP H.265 Main 1080p50 → MediaMTX → SRT** | MediaMTX | **267 ms** | 229–294 |
| RTSP H.265 Main 1080p25 → MediaMTX → SRT | MediaMTX | 375 ms | 350–447 |
| SRT H.264 1080p25 → MediaMTX (pull `?latency=20`) → SRT | MediaMTX | 407 ms | 380–453 |
| SRT H.264 1080p25 → MediaMTX (pull, default latency) → SRT | MediaMTX | 538 ms | 469–839 |

FR7 through MediaMTX: `2026-12-01-fr7-srt-h264-via-mediamtx.md`. On the Pi,
add the decoder: ~40 ms in H.264, ~5 ms in HEVC (ADR 0020).

### What both cameras teach

- **Frame rate is the setting that matters**: 25 → 50 fps saves ~110 ms
  (FR7) to ~200 ms (UE150). Encoders count their delay in frames.
- Bit rate, picture size and I-frame mode change nothing measurable.
- Codec: H.265 ~50 ms better than H.264 on the UE150; no difference on the
  FR7.
- MediaMTX + SRT 20 ms add ~50–60 ms (FR7, direct vs MediaMTX). A source
  that MediaMTX **pulls in SRT** needs `?latency=20` in its URL, or the
  chain gets ~130 ms slower.
- FR7 at 25p through MediaMTX: RTSP/H.265 is ~30 ms faster than SRT/H.264
  on a PC, ~65 ms on the Pi (H.264 decoder delay).
- On both, most of the delay is **inside the camera**; the 150–200 ms goal
  is only reached by the FR7 read directly, before the Pi.

## 2. Streaming options

| | UE150 | FR7 |
|---|---|---|
| SRT | listener or caller, **H.264 or H.265** | listener or caller, **H.264 only** (fixed by Sony) |
| RTSP | yes (not tested) | H.264 or H.265, `rtsp://…/media/video1`, TCP |
| NDI | NDI HX2 (not tested) | NDI\|HX2, H.264/H.265, licence included (not tested) |
| 50 fps stream | yes, in SRT H.265 at 16–24 Mb/s | only when the camera output is **1080p** (output in 1080i caps the stream at 25 fps); this also changes the SDI/HDMI output |
| Change settings by CGI | yes, SRT stream stopped first, `POST` | yes, `GET`, live (picture back in a few seconds) |
| Fits the Pi player (HEVC 8-bit or H.264, ADR 0020) | yes, SRT H.265 directly | yes: SRT H.264 directly (since 2026-12-01, ~35 ms more decoding than HEVC, at most one H.264 1080p50 per Pi 4 next to 3 HEVC), or RTSP H.265 **Main** pulled by MediaMTX and served in SRT (default H.265 profile is Main 10, to change) |

## 3. Control protocol

| | UE150 | FR7 |
|---|---|---|
| Interface | HTTP CGI, **documented** by Panasonic | HTTP CGI of the web app, **not documented** (read in the web app; may change with firmware). VISCA over IP documented (UDP 52381, needs SETUP switch 3) |
| Authentication | none by default ("User auth." off); Digest when on | Digest **+ `Referer` header** required |
| Speed command | `#PTS[pan][tilt]`, 01–99 (50 = stop) | `PanTiltMove=<direction>,<pan>,<tilt>`, 0–50 |
| Zoom / focus speed | `#Z` / `#F` 01–99 | `ZoomMove` 0–32766 / **no focus speed over HTTP** (`Move=near\|far` ignored, even with a picture): emulated with `AbsoluteFocus` steps, ~4 per second (each answered in ~0.23 s), small steps fairly smooth |
| Minimum gap | 40 ms (manual) | none documented (40 ms used) |
| Keep-alive | no (one connection per command) | yes |
| Command answer, while driving | 24–53 ms from the PC; Pi median 34 ms | 13–100 ms from the PC (most 40–50) |
| Commands in a burst | — | slows down: median 120 ms, up to 336 ms |
| Mechanical start after the command | ~75 ms | not measured |
| Acceleration ramp | ~200 ms | not measured (`RampCurve` setting 1–9, at 8) |
| Stop → head still | 75–160 ms | < 700 ms (only one coarse reading) |
| **Stops by itself without commands (watchdog)** | not measured | **no** (kept moving 9 s) |
| Presets | 100, `#R` / `#M` | 100, `PresetCall` / `PresetSet` (speed 1–25) |
| Position read | `#APC` (4 hex), `#PTV` all axes | `AbsolutePTZF` (pan/tilt 5 hex), `PtzfStatus` |
| Absolute move | `#APS` (answers at once) | `AbsolutePanTilt` (answers **only at the end of the move**) |
| Notifications of other controllers | yes (TCP events, 5 receivers) | not found |
| Tally lamp from outside | TSL 5.0 (not tested) | VISCA tally (15 s expiry), `tally.cgi` settings (not tested) |

## 4. For the choice, in short

- **Picture latency**: FR7 better (~267 ms vs ~350 ms to the PC through
  MediaMTX, with a method that is unfavourable to the FR7), provided its
  output is set to 1080p50.
- **Control**: UE150 better documented, faster and steadier per command,
  real focus speed; FR7 depends on an undocumented interface, has only an
  emulated focus speed over HTTP (position steps, ~4 per second) and does
  not stop by itself.
- **Integration**: UE150 sends SRT H.265 straight to MediaMTX; FR7 needs
  RTSP H.265 Main pulled by MediaMTX.

## 5. To measure for an equal comparison

1. UE150 with method B (color bars: `aw_cam` `DCB:1` / `DCB:0`), direct and
   through MediaMTX, 1080p50 H.265 — then both cameras on the same method.
2. FR7 with method A (head motion, `AbsolutePTZF` polling), for its
   mechanical start and ramp.
3. UE150 watchdog (agent killed in the middle of a move).
4. UE150 RTSP and NDI HX2; FR7 NDI|HX.
5. Real glass-to-glass on site (clock in front of the cameras, high-speed
   video of the Pi's screen), Pi decoding included.
6. ~~FR7 focus speed with a picture~~: `Move` ignored; emulated with
   `AbsoluteFocus` steps (2026-12-01).

## 6. Trying a new camera model

Same checklist, results added to this page:

- protocol sheet in `docs/drivers/` (transport, auth, commands, errors,
  ranges), driver or declarative definition, tests with a fake camera;
- per command: answer time while driving and in bursts, stop time,
  watchdog (no stop for 10 s at a slow speed), mechanical start and ramp;
- stream options (SRT/RTSP/NDI, H.264/H.265, profiles, 50 fps conditions);
- picture latency with methods A and B, direct and through MediaMTX, at
  25 and 50 fps;
- never store or delete a preset on a test camera; put every setting back
  and check it.
