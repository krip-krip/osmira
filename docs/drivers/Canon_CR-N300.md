# Canon CR-N300 — protocol sheet

Driver: `modules/osmiracam/src/osmiracam/control/drivers/canon_wvhttp.py`
(`control.driver = "canon_wvhttp"`). Tested on a CR-N300, firmware **1.1.1**,
WebView protocol **5.0.0**, on 2026-12-09, after a factory reset (50 Hz).
Measurements: `docs/mesures/2026-12-09-canon-cr-n300.md`.
Comparison with the other models: `docs/mesures/camera-comparison.md`.

Canon calls its control protocol "XC protocol" (used by its RC-IP100
controller and its software). Its specification is not in the user manuals:
everything below was read in the camera's own web app
(`/admin/admin.bundle.js`), then checked on the camera. A firmware update
may change it.

Manuals kept locally only (`docs/PTZ_manuals/`, ignored by git), from
Canon's support site, in French: installation guide, *Guide de paramètres*
(settings guide, 125 pages: streams, SRT, RTSP, factory reset), user manuals
of *Remote Camera Control Application*, *Multi-Camera Orchestration* and
*Webcam Driver*.

## 1. Transport and authentication

| Item | Value |
|---|---|
| Protocol | HTTP/1.1 `GET`, port 80 (server `vb`) |
| Commands | `GET /-wvhttp-01-/control.cgi?<param>=<value>&<param>=<value>…`: **several parameters in one request** (pan, tilt and their speeds; or every stop) |
| Readings | `GET /-wvhttp-01-/info.cgi`: every parameter, about 29 kB, ~40 ms; `info.cgi?item=c.1.pan` one parameter, ~23 ms (a list of items is ignored: everything comes back) |
| Answer | **always HTTP 200**: one line per parameter taken, `c.1.<param>:=<value>` (`==` when the value did not change); a refusal is a body starting with `--- WebView Livescope Http Server Error ---` then the reason (`Invalid Parameter Value`, `Parameter Missing`…) |
| Session | **not needed** for `control.cgi`. The web app opens one (`open.cgi?s.priority=40&comparable=admin`, then `&s=<id>` on each call, `close.cgi?s=<id>`) |
| Authentication | HTTP **Digest**, `realm="Administrator"`, on the admin pages and RTSP |
| **Guest control** | **by default `control.cgi` needs no account at all**: the guest user may drive the camera (`open.cgi` without credentials answers `s.authority.control:=enabled`). Anyone on the network can move it, whatever password the driver sends. Restrict the guest user in the camera's user settings on a real site |
| Default account | **none**: the administrator is created at the first setup (Camera Search Tool or the web page). Forgotten password: factory reset (§6) |

## 2. Commands

| Action | Parameters | Range, notes |
|---|---|---|
| Pan | `pan=left\|right\|stop`, `pan.speed.dir=<v>` | v in **1/100 degree per second**, 20–10000 (0.2–100 °/s), exact (10000 measured 101 °/s, 3000 29.7 °/s); a higher value is cut to 10000 |
| Tilt | `tilt=up\|down\|stop`, `tilt.speed.dir=<v>` | same units, 20–10000 |
| Zoom | `zoom=tele\|wide\|stop`, `zoom.speed.dir=<v>` | 0–15 (0 still moves, slowly) |
| Focus speed | `focus.action=near\|far\|stop`, `focus.speed=<v>` | 0–2; **also works in autofocus**: the lens moves, the camera stays in auto and focuses again |
| Focus mode | `focus=auto\|manual` | also `focus.action=one_shot` (one-shot AF) |
| Preset recall | `p=<n>` | 1–100; moves at the speed stored with the preset (`p.<n>.pan.speed`…); `p.ptzspeed` is taken but changed nothing measurable (~1.4 s back from 30° in every case) |
| Preset store | — | not found in the web app: the driver does not store presets |
| Stop everything | `pan=stop&tilt=stop&zoom=stop&focus.action=stop` | one request |
| Image | `is=off\|on1\|on2` (stabilizer), `shooting=fullauto\|manual\|scene`, `exp=auto\|av\|tv\|manual`, `me.shutter`… | used for the measurements only, not by the driver |
| Ramps | `pan.ramp`, `tilt.ramp` 0–2 (default 1) | 0 saves ~25 ms at the start, no more |

Not available over `control.cgi`: color bars (`colorbar` → `Parameter
Missing`; the web app lists it as a system setting).

## 3. Positions and ranges (`info.cgi`)

| Parameter | Range | Notes |
|---|---|---|
| `c.1.pan` | −17000…17000 | 1/100 degree |
| `c.1.tilt` | −3000…10000 | 1/100 degree |
| `c.1.zoom` | 6340 (wide)…340 (tele) | horizontal angle of view in 1/100 degree |
| `c.1.focus.value` | — | lens position, read only |
| `c.1.pan.status`, `tilt.status`, `zoom.status` | 0 / 1 | 1 while moving |
| `p.<n>.*` | 100 presets | factory: only preset 1, `home` (pan 0, tilt 0, wide) |

Positions refresh about every 100–120 ms.

## 4. Behaviour that matters for safety

| Check | Result |
|---|---|
| **Watchdog** | **none**: pan at 3 °/s with no command for 7 s kept moving at a constant speed |
| Session closed while moving | the camera **keeps moving** |
| Stop | answered in 18–43 ms; head still within the next position refresh |
| Command answer while driving | 18–43 ms (most 20–35) |

As with the FR7, only the driver's stop stops the camera: the agent's stop on
exit, loss of the gamepad or of the controlled camera is the only safety.

## 5. Video

| Item | Value |
|---|---|
| Streams | 3 (main, sub 1, sub 2), H.264 or **H.265** (not with NDI\|HX or RTMP on; not with ALL-I) |
| Factory main stream | H.264 High 1920×1080 50 fps, CBR 20 Mb/s, AAC audio |
| RTSP | `rtsp://<user>:<pass>@<camera>:554/rtpstream/config1` (main; `config2`, `config3` the sub streams), Digest; **UDP noticeably faster than TCP** (§ measurements) |
| SRT | off by default; caller or listener, latency, stream ID, AES 128/192/256 |
| Also | NDI\|HX (off), RTMP (off), RTP multicast, HDMI/SDI output |
| JPEG snapshot | `GET /-wvhttp-01-/image.cgi` (guest allowed) |

Factory image settings to change for remote driving: **auto slow shutter**
(on: in a dim room the shutter goes to 1/40 and every other frame of the
50 fps stream is a repeat) and the **image stabilizer** (`is=on1`: it holds
the picture at the start of a pan, which comes late then jumps).

## 6. Factory reset (settings guide p. 103)

Power off (no power switch: unplug), hold RESET (recessed, use a pin), power
on, release about 5 s after the POWER lamp lights green; done when it stops
blinking. Everything is reset (accounts, network, presets). The camera then
takes DHCP, or a link-local `169.254.x.x` address without DHCP, and serves
its first-setup page (administrator, language, then frame frequency,
network, date).

## 7. Settings of the source in the Core

`control.driver = "canon_wvhttp"`, host = camera address, username/password
= an account of the camera, options as needed (`min_interval_ms` 40,
`timeout_ms` 1000, `auth` digest, `pan_tilt_max_speed` 10000 = 100 °/s at
full stick; lower it, e.g. 3000, for finer control).
