# Measurements — UE150 streaming settings vs picture latency (2026-11-29)

Follow-up of `2026-11-29-ptz-to-picture-latency.md`: most of the ~400 ms
from head motion to picture is inside the camera. Here, the streaming
settings of `cam1` (AW-UE150, firmware V3.20, `192.168.105.51`) are changed
one at a time, each change validated by the operator, and the same
measurement is repeated.

DNR, image settings and presets were not touched.

## Method

Full procedure: `protocol-ptz-to-picture-latency.md`.

Same scripts as the previous note (`tools/ptz_latency_probe.py`, 4
out-and-back pans per series, then `tools/ptz_latency_xcorr.py`), from the
PC, on the SRT stream through MediaMTX (`read:cam1`). Each series gives the
lag between the head speed (polled `#APC`) and the picture motion. The
camera is put back to its start position after each series (`#APS`).

Between two series with the same settings, the lag varies by about ±10 ms;
from one session to another (morning vs afternoon), up to 50 ms (400 then
350 ms at 16 384 kb/s). Two series per setting, plus a control series back on
the original setting.

## How the settings are changed (firmware V3.20)

Learnt from the camera's web page (`/js/pc/setting_imageOrAudio.js`), the
manual (02.94) being incomplete:

- Admin level, **Digest** authentication (`realm="Control"`).
- SRT uses the H.265 channel 1 settings (`h265_*_ch1`). They can be changed
  only while the SRT stream is stopped:
  1. `GET /cgi-bin/srt_ctrl?cmd=stop` → `204`;
  2. `POST /cgi-bin/set_h265` with
     `h265_transmit=1&h265_resolution=1920&framerate=50&h265_bandwidth=…`;
  3. `GET /cgi-bin/srt_ctrl?cmd=start` (answers `503`, but the stream
     restarts by itself);
  4. check with `GET /cgi-bin/get_video_over_ip` (`h265_bandwidth_ch1`…).
- A `GET` on `set_h265`, a change while streaming, or a value outside the
  allowed list is **silently ignored**: `200` (or `503`) with the current
  settings echoed.
- Allowed bitrates for SRT H.265 at 1920×1080: **16 384, 20 480, 24 576
  kb/s at 50 fps**; 1 024 to 14 336 kb/s at 25 fps and below.
- Picture back in MediaMTX about 10 s after the stop (on the Pi as well,
  automatic reconnection).

## Results — bitrate and frame rate (1920×1080, SRT H.265)

| Setting | Series (ms) | Lag |
|---|---|---|
| 16 384 kb/s, 50 fps (original) | 350, then 345 (control at the end) | **~350 ms** |
| 20 480 kb/s, 50 fps | 350, 350 | **~350 ms** |
| 24 576 kb/s, 50 fps | 340, 340 | **~340 ms** |
| 8 192 kb/s, 25 fps | 540, 545 | **~540 ms** |

Correlation 0.96–0.97 for every series. One series at 20 480 ran during the
stream restart (no frames) and was discarded.

- **Bitrate has no effect** between 16 and 24 Mb/s (10 ms is within the
  noise).
- **25 fps adds ~200 ms.** The encoder delay counts mostly in frames
  (~17 frames at 50 fps, ~13–14 at 25 fps): keep 50 fps.

`cam1` was put back to 16 384 kb/s, 1920, 50 fps; the Pi showed it again
(49.8 fps).

## Results — SRT H.264 instead of H.265

Stream mode changed with `POST /cgi-bin/set_stream_mode` (`mode=srt_h264`),
SRT stream stopped first: `200`, picture back in MediaMTX in ~11 s, no
camera restart (head position unchanged). The H.264 channel 1 had its own
settings: 1920, **25 fps, 10 240 kb/s**, `f_priority=1`, quality `low`. It
was changed like H.265, with `POST /cgi-bin/set_h264`
(`h264_transmit`, `h264_resolution`, `framerate`, `h264_bandwidth`), stream
stopped.

Stream received: H.264 High, level 4.0, `has_b_frames=0`, one reference
frame, `IPPP…`, one I frame per second.

| Setting | Series (ms) | Lag |
|---|---|---|
| H.264, 1920, 25 fps, 10 240 kb/s (as found) | 625 | **~625 ms** |
| H.264, 1920, 50 fps, 16 384 kb/s | 400, 400 | **~400 ms** |
| *H.265, 1920, 50 fps, 16 384 kb/s (above)* | *350, 345* | *~350 ms* |

The second H.264 50 fps series has a lower correlation (0.75, probably
something moving in the shot) but the same lag.

- **H.264 is ~50 ms slower than H.265** at the same frame rate and bitrate
  (and ~85 ms slower at 25 fps). No gain: keep SRT H.265.
- `ptzview` decodes HEVC only: during this test the Pi showed `cam1` as
  connected but without picture (NO SIGNAL, 0 fps; log: "le décodeur ne
  propose pas DRM_PRIME").

Restored: H.264 channel back to 1920, 25 fps, 10 240 kb/s; mode back to
`srt_h265` (1920, 50 fps, 16 384 kb/s). The Pi showed `cam1` again
(49.8 fps). Control series on H.265: **365 ms** (correlation 0.97), in the
range of the reference.

## Conclusions

- The best setting is the original one: **SRT H.265, 1080p50**, any
  allowed bitrate (16 384 kb/s kept). About 350 ms from head motion to
  picture on the PC.
- None of bitrate, codec or a lower frame rate reduces the camera's encoder
  delay; the frame rate makes it worse when lowered.
- Not tested, by choice: resolution 1280 (not wanted in production), DNR
  (image quality), RTSP and NDI HX2 outputs.
- What remains on the camera side: the encoder delay itself (~300 ms,
  firmware), the pan/tilt acceleration ramp (~200 ms, camera menu).
