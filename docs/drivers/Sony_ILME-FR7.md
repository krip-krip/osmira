# Sony ILME-FR7 — protocol sheet

Driver: `modules/osmiracam/src/osmiracam/control/drivers/sony_cgi.py`
(`control.driver = "sony_cgi"`). Tested on an ILME-FR7, firmware **4.00**
(`SoftVersion`, CGI version 8.0.1.0.0), lens FE PZ 28-135 mm F4 G OSS,
2026-12-01. Measurements: `docs/mesures/2026-12-01-sony-fr7-cgi.md`.
Comparison with the other models: `docs/mesures/camera-comparison.md`.

Sony does not publish this HTTP interface for the FR7. Everything below was
read in the camera's own web app (`/stm6/internal.js`,
`/liveviewer/liveviewer.min.js`) and in its parameter description
`/home/l4/capability.json` (gzip), then checked on the camera. A firmware
update may change it.

Manuals kept locally only (`docs/PTZ_manuals/`, ignored by git), from Sony's
support site:

- *ILME-FR7 VISCA Command List*, software version 1.10 (VISCA over IP);
- *ILME-FR7 free-d Integration manual* v1.10 (position output for AR/VR,
  not control).

## 1. Transport and authentication

| Item | Value |
|---|---|
| Protocol | HTTP/1.1 `GET`, port 80 (nginx) |
| Setting commands | `GET /command/<cgi>.cgi?<Param>=<value>` |
| Readings | `GET /command/inquiry.cgi?inq=<group>`, answer `A=1&B=2&…` |
| Authentication | **HTTP Digest**, `realm="ILME-FR7"`, MD5, `qop=auth` (administrator account) |
| **Referer** | **required**: without a `Referer` header pointing at the camera, every CGI answers **403**, even with good credentials (CSRF protection). The driver sends `Referer: http://<host>/` |
| Answers | **204** taken, **400** unknown parameter or value out of range, 401 credentials, 403 no Referer |
| Keep-alive | supported: the Digest challenge is answered once per connection (1 × 401 for 20 commands) |
| Commas in values | accepted plain or encoded (`%2C`) |

## 2. Commands used by the driver

| Action | Request | Values |
|---|---|---|
| Pan/tilt speed | `ptzf.cgi?PanTiltMove=<dir>,<pan>,<tilt>` | dir `left`, `right`, `up`, `down`, `up-left`, `up-right`, `down-left`, `down-right`; speeds 0–24 ("normal" speed step) or 0–50 ("extended") |
| Pan/tilt stop | `ptzf.cgi?PanTiltMove=stop,0,0` | |
| Zoom speed | `ptzf.cgi?ZoomMove=tele\|wide,<speed>` | 0–32766 |
| Zoom stop | `ptzf.cgi?ZoomMove=stop,0` | |
| Focus mode | `ptzf.cgi?FocusMode=auto\|manual` | |
| Focus speed (emulated) | `ptzf.cgi?AbsoluteFocus=<hex>` | 0000 far … ffff near; manual focus only; see below |
| Recall preset | `presetposition.cgi?PresetCall=<n>,<speed>` | n 1–100, speed 1–25 (option `preset_speed`, 25) |
| Store preset | `presetposition.cgi?PresetSet=<n>,<name>,on` | blocked unless `allow_preset_store`; **never sent to the test camera** |
| Speed step | `inquiry.cgi?inq=ptzf` → `PanTiltSpeedStep=normal\|extended` | read once when the driver starts (200–400 ms) |

Generic speed `v` in −1…1: direction from the signs (pan > 0 = right,
tilt > 0 = up, zoom > 0 = tele, as for Panasonic), size `round(|v| × max)`,
at least 1 when `v ≠ 0`. The stop sent on start, camera change, input loss
and agent exit is `PanTiltMove=stop,0,0` then `ZoomMove=stop,0`.

`PanTiltMove` takes both speeds even for a pure direction (`right,15,0`).
The web app sends every stop twice; the driver sends it once and the common
base retries it until the camera answers.

### Focus speed: emulated with `AbsoluteFocus` steps

`ptzf.cgi?Move=near|far,<0..127>` (and `Move=stop,focus`) is **taken (204)
but the lens does not move**, in manual focus, whatever the speed or with
`,image1`: tried in the dark, then again with a picture (2026-12-01), the
reported `AbsoluteFocus` never changed. The camera's own live viewer drives
the focus with a **position slider** (`AbsoluteFocus`), which works.

So the driver emulates a focus speed (generic focus > 0 = far = lower
value):

- at the start of each press it reads `FocusMode` and `AbsoluteFocus`
  (`inq=ptzf`): the autofocus, the web app or a preset may have moved it;
- while the speed is held, the common base calls the driver again every
  `focus_repeat_s` (0.1 s); each call sends `AbsoluteFocus` = position ±
  step, step = |speed| × `focus_max_step` (option, 5120 by default; the DS4
  profile limits focus to 0.4, hence steps of 2048, about 3 % of the
  range), kept within 0000–ffff;
- each `AbsoluteFocus` is answered in about **0.23 s**, whatever the step,
  so steps go at about 4 per second. Chosen on the bench with the DS4:
  steps of 256 and 512 were not sensitive enough, 1024 still slow, 2048
  (default 5120 × 0.4) right: small jumps, but a usable speed;
- release: nothing to send (each step goes to a fixed position, nothing
  keeps moving); the stop does not touch the focus;
- in **autofocus** the press is ignored, with a warning in the agent's log:
  the operator switches to manual first (L3 on the DS4). The driver never
  changes the focus mode by itself;
- while the focus is held, a pan/tilt or zoom change still goes first, but
  it may wait for the focus step on its way (up to ~0.25 s).

A real focus speed exists in VISCA (`8x 01 04 08 2p/3p FF`): a later driver.

## 3. Other useful requests (not in the driver)

| Purpose | Request | Notes |
|---|---|---|
| Model, firmware, lens | `inquiry.cgi?inq=system` | `ModelName`, `SoftVersion`, `LensModelName`, `Power` |
| Positions | `inquiry.cgi?inq=ptzf` → `AbsolutePTZF=<pan>,<tilt>,<zoom>,<focus>` | pan/tilt 5 hex digits (two's complement on 20 bits), zoom and focus 4 |
| Moving or not | `PtzfStatus=<pan>,<tilt>,<zoom>,<focus>` | `idle` / `moving` |
| Absolute pan/tilt | `ptzf.cgi?AbsolutePanTilt=<pan>,<tilt>,<speed 1..50>` | **the HTTP answer only comes at the end of the move** |
| Absolute focus | `ptzf.cgi?AbsoluteFocus=<0000..ffff>` | works in manual focus (0000 far … ffff near); used by the driver for the focus speed |
| Preset list | `inquiry.cgi?inq=presetposition` | `PresetNum=100`, `PresetName` |
| Color bars | `camera.cgi?ColorBar=on\|off` | used for the latency measurement |
| Stream settings | `inquiry.cgi?inq=codecconfig`, `inq=stream`, `inq=srt` | see §5 |
| Every parameter | `GET /home/l4/capability.json` | gzip; names, values, get/set CGI |

Pan range: `09ca7` (+170°, left) to `f6359` (−170°, right); about 236 units
per degree. Tilt: `fe45b` (−30°) to `0b3b0` (+195°) with the ceiling setting
off.

## 4. Behaviour measured on the camera

- Pan/tilt speed 15 of 50 for 0.26 s, there and back: same position
  within 12 units (0.05°).
- **No watchdog**: a pan at speed 8 went on for 9 s without any new
  command; the stop ended it within 0.7 s. The agent's stop on input loss,
  camera change and exit is therefore what keeps the camera safe.
- Time per command (HTTP answer): 13–100 ms while driving; up to 336 ms
  (median 120 ms) when commands are sent back to back.

## 5. Video (for OsmiraCam)

On the test camera: stream mode **SRT listener**, port 2110, SRT latency
20 ms, stream 1 in H.264 High 1080p25, 16 Mb/s CBR, one I-frame per second,
no B-frames. Command-to-picture latency (color bars toggled over HTTP,
picture decoded on a PC): about **350 ms** in H.264 over SRT, **330 ms** in
H.265 Main over RTSP, **310 ms** in H.264 over RTSP (measurements file).
RTSP URL: `rtsp://<user>:<password>@<camera>/media/video1` (stream setting
RTSP, port 554, authentication on).

**Lowest latency: 50 fps.** The stream frame rate follows the HDMI output
format: with the output in 1080i the stream is limited to 25 fps. Setting
`monitoring.cgi?MonitoringOutputFormat=s1920plva_h1920p` (output 1080p50)
lets stream 1 run at 50 fps: about **200 ms** command-to-picture over RTSP
(H.264 or H.265), about 270 ms through MediaMTX. Picture size, bit rate and
I-frame mode change nothing measurable.
**H.265 is not possible over SRT**: Sony's help guide fixes codec 1 to
H.264 when the stream setting is RTMP, SRT-Caller or SRT-Listener (hence the
400 on `codecconfig.cgi?ImageCodec1=h265`); H.265 only with RTSP or NDI|HX.
Through MediaMTX: pulled in SRT, the source URL needs `?latency=20`
(`srt://<camera>:2110?latency=20`), else ~130 ms more; the camera's
listener takes one client only. At 25p, RTSP/H.265 pulled by MediaMTX
stays ~30 ms faster than SRT/H.264 (and ~35 ms more on the Pi for the
H.264 decoder): `docs/mesures/2026-12-01-fr7-srt-h264-via-mediamtx.md`.
Firmware 4.00 is the latest (checked 2026-12-01). Help guide: "Setting the
Video Codec for Streaming" and "About Streaming"
(helpguide.sony.net/ilc/2240/v1/en/). SRT latency setting: 20–8000 ms
(factory 120).

## 6. VISCA over IP (alternative)

UDP 52381, documented by Sony (VISCA Command List). **Enabled only by the
SETUP switch 3 of the camera, taken into account at the next power-on.** No
answer on the test camera (switch off, or UDP filtered on the way). It has a
real focus speed command and works across brands (Sony, PTZOptics…): a later
driver.

## 7. Settings of the source in the Core

`control.driver = "sony_cgi"`, host = camera address, username/password =
an administrator account of the camera, options as needed
(`min_interval_ms` 40, `timeout_ms` 1000, `auth` digest,
`pan_tilt_max_speed` auto, `preset_speed` 25, `focus_max_step` 5120).
