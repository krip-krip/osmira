# Panasonic AW-HUE150 / AW-UE150 — protocol sheet

Driver: `modules/osmiracam/src/osmiracam/control/drivers/panasonic_aw.py`
(`control.driver = "panasonic_aw"`). AW-HUE150 is the North-American model
name of the AW-UE150; both share the same firmware and protocol. The AW-HE145
uses the same interface.
Comparison with the other models: `docs/mesures/camera-comparison.md`.

This sheet replaces the manufacturer manuals in the repository. They are kept
locally only (`docs/PTZ_manuals/`, ignored by git) and can be downloaded from
Panasonic's support site:

- *HD/4K Integrated Camera Interface Specifications, AW-UE150/AW-HE145*
  (Apr. 2022): PTZ and camera commands, update notifications, errors.
- *Integrated Camera Interface Specifications — Supplement for Web Control*,
  AW-UE150 firmware 02.94: access levels, streaming (SRT, RTSP, NDI…),
  network and setup CGIs.

## 1. Transport

| Item | Value |
|---|---|
| Protocol | HTTP/1.1 `GET`, port 80 (RS-422 9600 8N1 also exists, unused) |
| PTZ / lens commands | `GET /cgi-bin/aw_ptz?cmd=%23<command>&res=1` |
| Camera (image) commands | `GET /cgi-bin/aw_cam?cmd=<command>&res=1` |
| Answer | `200 OK`, body = echo of the command in the camera's answer format |
| `res` | always `1` |
| `#` | must be URL-encoded as `%23` |
| Keep-alive | **not supported**: one TCP connection per command (driver sends `Connection: close`, no pooling) |
| Minimum gap | **40 ms between two PTZ commands** (manual, chapter 4) |

Two command families (manual, chapter 3):

- **PTZ commands** start with `#` (`#PTS5050`). The answer starts with a
  lower-case letter and drops the `#` (`pTS5050`).
- **Camera commands** use a `:` before the data (`OAF:1`, `DCB:1`), answer
  in the same form. Queries start with `Q` (`QID` → `OID:AW-UE150`).

The manual also asks to send setting commands only when a change is needed,
never periodically.

## 2. Access and authentication

From the Web Control supplement:

| "User auth." menu | Live level (video + camera control) | Admin level (setup CGIs) |
|---|---|---|
| OFF (factory default) | no credentials | administrator credentials |
| ON | camera-control or administrator credentials | administrator credentials |

`aw_ptz` and `aw_cam` are Live level. The manual does not give the
authentication scheme; the camera uses **HTTP Digest** (`realm="Control"`,
`qop="auth"`), checked on the Admin level of firmware V3.20 (2026-11-29).
It is the driver option `auth` (`digest` by default). "User auth." is OFF
on the test cameras, so Live control needs no credentials there. HTTP `401`
is reported as "authentication refused".

## 3. Commands used by the driver

Speeds are two digits, `01`–`99`, **`50` = stop**. The driver maps a generic
speed `v` in −1…1 to `50 + round(v × 49)`, clamped (so `01`…`99`).

| Action | Command | Answer | Values |
|---|---|---|---|
| Pan + tilt speed | `#PTS[pan][tilt]` | `pTS[pan][tilt]` | pan `01` left max … `99` right max; tilt `01` down max … `99` up max |
| Zoom speed | `#Z[nn]` | `zS[nn]` | `01` wide max … `49` wide min, `50` stop, `51` tele min … `99` tele max |
| Focus speed | `#F[nn]` | `fS[nn]` | `01` near max … `99` far max, `50` stop |
| Recall preset | `#R[nn]` | `s[nn]` | `00` = preset 1 … `99` = preset 100 |
| Store preset | `#M[nn]` | `s[nn]` | same; blocked unless `allow_preset_store` |
| Focus mode | `#D1[0/1]` | `d1[0/1]` | `0` manual, `1` auto |

The stop sent on start, on camera change, on input loss and on agent exit is
`#PTS5050`, `#Z50`, `#F50`.

Separate pan (`#P[nn]` → `pS[nn]`) and tilt (`#T[nn]` → `tS[nn]`) commands
exist; the driver always sends `#PTS` (one command, one 40 ms slot).

### Preset recall timing

`#R07` answers `s07` **as soon as the command is received**; the end of the
move is only reported by an update notification `q07` (§6). Preset delete is
`#C[nn]`. The driver never sends `#M` without the explicit option, and never
sends `#C`.

## 4. Other useful commands (not in the driver yet)

Used by hand during tests, or candidates for later features.

| Purpose | Command | Answer / values |
|---|---|---|
| Model | `aw_cam` `QID` | `OID:AW-UE150` |
| Software version | `aw_cam` `QSV` | `OSV:V01.00` |
| Power | `#O[0/1]`, query `#O` | `p0` standby, `p1` on |
| P/T absolute position (read) | `#APC` | `aPC[pan 4 hex][tilt 4 hex]` |
| P/T absolute move | `#APC[pan][tilt]` | 4 hex digits each, `8000` = centre |
| P/T absolute move with speed | `#APS[pan][tilt][speed 2 hex][table]` | speed `1D` max in the example; table `0` slow, `1` mid, `2` fast |
| Zoom position | `#GZ` → `gz[3 hex]`; set `#AXZ[3 hex]` → `axz…` | `555` wide … `FFF` tele; `---` in standby |
| Focus position | `#GF` → `gf[3 hex]`; set `#AXF[3 hex]` | `555` near … `FFF` far; set only in manual focus |
| All positions | `#PTV` | `pTV[pan][tilt][zoom][focus][iris]` |
| Lens position notifications | `#LPC[0/1]` | `lPI[zoom][focus][iris]` every 300 ms when on |
| Latest error | `#RER` | `rER[code]`, e.g. `33` fan 1, `40` high temperature, `52` P/T init error |
| Preset speed | `#UPVS[nnn]` | |
| Freeze during preset | `#PRF[0/1]` | |
| All camera data | `GET /live/camdata.html` | one batch with every setting |

Pan/tilt ranges: pan `2D09` (−175°) to `D2F5` (+175°), tilt `5555` (−30°) to
`8E38` (+90°).

## 5. Errors

The answer body (still HTTP 200) starts with `eR` for PTZ commands, `ER` for
camera commands, followed by the error number and the command:

| Answer | Meaning | Example |
|---|---|---|
| `eR1:AX` / `ER1:XF` | command not supported | unknown command, or `#APS` without its table digit |
| `eR2:AXZ` | busy, or in standby (power off) | any command in standby |
| `eR3:AXZ` | value out of range | `#AXZ000` |

The driver turns them into `CameraError` ("not supported", "busy or in
standby", "out of range"), as well as HTTP errors, timeouts
(`timeout_ms`, 1000 ms by default) and `401`.

## 6. Update notifications (TCP, for later)

Used to know what another controller (RP150 panel, web page) changes, and the
end of a preset move.

- Start: `GET /cgi-bin/event?connect=start&my_port=<tcp port>&uid=0` →
  `204 No Content`. The camera then **connects to the client** on that TCP
  port and pushes messages.
- Stop: same URL with `connect=stop` (must be sent on exit). Start again
  after a network cut.
- At most **5 receivers** per camera; an RP controller counts as one.
  `GET /cgi-bin/man_session?command=get` → `Event session:N`.
- Frame: 22 reserved bytes, 2-byte size, 4 reserved, payload
  (`size − 8` bytes, max 504), 24 reserved. Payload:
  `\r\n<answer>\r\n` (`\r\np1\r\n`, `\r\nDCB:1\r\n`).
- Periodic: version (`qSV…`) every 60 s; errors (`rER…`) every 30 s while
  present, `rER00` once on recovery; `q[nn]` at the end of a preset recall;
  `OWS` / `OAS` at the end of AWB / ABB.

Not all commands are notified (see the "Update notification" column of the
manual's command list).

## 7. Streaming (Web Control supplement)

The test cameras stream **SRT / H.265**, camera as **listener** on port 2020,
MediaMTX as caller (`docs/environnement-de-test.md`). Relevant CGIs:

| Purpose | CGI | Level |
|---|---|---|
| Start / stop SRT stream | `/cgi-bin/srt_ctrl?cmd=start\|stop` | Live |
| SRT status | `/cgi-bin/get_srt_status` → `status=0/1` | Live |
| SRT settings | `/cgi-bin/set_srt_info` (`mode` 0 client / 1 listener, `dip_addr`, `dport`, `lport`, `ttl`, `latency`, `encryption` 0/AES-128/AES-256, `passphrase`) | Admin |
| Read SRT settings | `/cgi-bin/get_srt_info` | Admin |
| TSL 5.0 tally input | `/cgi-bin/set_tsl_info` (`index` 0–65534, `port`), `get_tsl_info` | Admin |

Stream modes include `srt_h264`, `srt_h264_uhd`, `srt_h265`, `srt_h265_uhd`;
the available CGIs depend on the camera's streaming mode.

Changing the SRT encoder settings (firmware V3.20, checked 2026-11-29;
details in `docs/mesures/2026-11-29-ue150-streaming-settings.md`):

1. `GET /cgi-bin/srt_ctrl?cmd=stop` (`204`); settings are refused while
   streaming;
2. `POST /cgi-bin/set_h265` with `h265_transmit=1&h265_resolution=1920&
   framerate=50&h265_bandwidth=16384` (`set_h264` with `h264_*` fields in
   `srt_h264` mode); stream mode: `POST /cgi-bin/set_stream_mode`
   (`mode=srt_h265`);
3. `GET /cgi-bin/srt_ctrl?cmd=start` (answers `503`, the stream restarts by
   itself, picture back in ~10 s);
4. check with `GET /cgi-bin/get_video_over_ip`.

A `GET` on `set_h265`, a change while streaming or a value outside the
allowed list is silently ignored (`200` with the current settings). SRT at
1920×1080, 50 fps: only 16 384, 20 480 or 24 576 kb/s; 1 024 to 14 336 kb/s
at 25 fps and below. TSL 5.0 could
light the camera's own tally lamp later.

## 8. Measured on the test bench (2026-11-28)

Cameras `192.168.105.51`–`.54`, `QID` = `OID:AW-UE150`, "User auth." off.
Details: `docs/mesures/2026-11-28-ue150-pilotage.md`,
`docs/mesures/2026-11-28-ds4-pi.md`, `docs/mesures/2026-11-28-pilotage-agent.md`.

**Directions** (checked on the picture): `#PTS6550` turns right, `#PTS5065`
tilts up, `#Z79` zooms in, `#F74` focuses far. The driver's conventions
(pan + = right, tilt + = up, zoom + = tele, focus + = far) are correct.
The **absolute position read back decreases** when panning right or tilting
up: keep it in mind for absolute positioning.

**Latency of one command** (HTTP round trip, answer included):

| From | Ping | Latency |
|---|---|---|
| PC, `osmiracam-ptz` | 6 ms | 24–53 ms |
| Pi 4, `curl` `#APC` | 4–6 ms | 18–25 ms |
| Pi 4, `osmiracam-ptz`, after the first | 4–6 ms | 22–37 ms |
| Pi 4, `osmiracam-ptz`, first command of the process | | 81–100 ms (Python loading, not the camera) |
| Pi 4, gamepad drive, 519 commands | | median 34 ms, 95 % < 48 ms, max 79 ms |

This fits the 40 ms minimum gap. In 2 min of driving, 2 112 computed speeds
became 391 pan/tilt commands: the rate limit keeps only the latest value.

**Stop**: always accepted (`#PTS5050`, `#Z50`, `#F50`). Ctrl+C during a 5 s
pan: stop confirmed, camera still. USB gamepad unplugged while moving: stop
sent 55 and 70 ms later.

**Speed feel**: zoom barely moves at 0.3 (`#Z65`) and is clear at 0.6; focus
is fast (0.5 for 1 s reaches the far end); pan/tilt at 0.2–0.3 is slow and
precise. Handled by the profile curve and maximum speeds.

**Positions**: `#APC` answers 4 hex digits for pan then 4 for tilt
(`aPC81718117`). `#APS` without the table digit → `eR1`; complete
(`#APS81718117100`) it is accepted. `#AXFE75` / `#AXZD47` restore focus and
zoom (zoom read back `D46`). The camera does not correct a 4-step tilt
difference (invisible on the picture).

**Command to picture** (2026-11-29, `docs/mesures/2026-11-29-ptz-to-picture-latency.md`):
mechanical start ~75 ms after `#PTS`, ~200 ms acceleration ramp, then the
picture follows the head ~400 ms later over SRT/H.265 (~200 ms on the
camera's MJPEG): most of the delay is inside the camera.
Bitrate (16–24 Mb/s) makes no difference; 25 fps adds ~200 ms; SRT H.264
is ~50 ms slower than H.265: keep SRT H.265 1080p50
(`docs/mesures/2026-11-29-ue150-streaming-settings.md`).

## 9. Open points

- Digest checked on the Admin level; to confirm on Live control with "User auth." on.
- Does the camera stop by itself when commands stop without a stop
  (agent killed, cable pulled)? Not measured yet.
- Update notifications (§6) for coexistence with an RP150 panel.
- TSL 5.0 tally to the camera's lamp.
