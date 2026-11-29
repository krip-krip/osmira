# Test protocol — PTZ command to picture latency

How to measure, remotely, where the delay between a PTZ command and the
picture moving goes: control path (command, mechanical start) and video
path (camera encoder, SRT, decoding). Used on 2026-11-29
(`2026-11-29-ptz-to-picture-latency.md`,
`2026-11-29-ue150-streaming-settings.md`). Written for the Panasonic
AW-UE150; other brands need their own position query (§7).

## 1. Principle

Everything is timed on **one clock** (the PC running the scripts), so no
clock synchronisation is needed.

1. Send a slow pan (`#PTS6550`, about 0.3 of full speed) for 1 s, then a
   stop, then the same move back.
2. While it moves, poll the head position (`#APC`) every 64 ms (the camera
   needs 40 ms between commands): this gives the **real head speed** over
   time.
3. At the same time, read the camera's video with ffmpeg, scale it down to
   160×90 grey, and compute the mean difference between consecutive
   frames: this gives the **picture motion** over time.
4. The video lag is the time shift that best aligns the two curves
   (cross-correlation, 5 ms steps). Expect a correlation ≥ 0.95.

Detecting the first moving frame per move is **not reliable** (a slow pan
barely changes the first frames): always use the cross-correlation.

## 2. What it measures, and what it does not

| Measured | How |
|---|---|
| Command acknowledged | HTTP answer to `#PTS…` |
| Mechanical start | first changed `#APC` after the command (±64 ms) |
| Acceleration ramp | growth of the position steps between polls |
| Stop | first two identical `#APC` after the stop |
| **Head motion → picture received on the PC** | cross-correlation |

Not measured: the Pi's own decoding and display (the PC's ffmpeg stands in
for it), and true glass-to-glass latency. Both need a high-speed video on
site (§9).

## 3. Prerequisites

- PC on the camera network and on MediaMTX's network; `ffmpeg` with SRT
  and HEVC, `python3` with `numpy`, `curl`.
- Camera reachable: `curl "http://<cam>/cgi-bin/aw_ptz?cmd=%23APC&res=1"`
  answers `aPC…`.
- MediaMTX path ready: `GET http://<mediamtx>:9997/v3/paths/get/<path>`
  shows `"ready": true` and an `H265` track.
- To change streaming settings only: the camera's **Admin** credentials in
  a netrc file outside the repository, readable by the user only:
  `machine <cam-ip> login <user> password <pass>` in
  `~/.config/osmira-cam1.netrc` (`chmod 600`). Never in git, never in
  the chat log.

## 4. Safety rules

- The camera **moves** (a small pan out and back per trial). Tell whoever
  is on site or watching the picture.
- **Never** store, delete or recall a preset: the scripts only send `#PTS`
  (speed/stop), `#APC` (query) and `#APS` (absolute move back to the start
  position).
- Nobody touches the gamepad on a station that drives this camera during a
  series (the agent sends nothing while the gamepad is idle).
- Every **settings change is validated by the operator** before it is sent,
  one parameter at a time, and put back afterwards.
- Settings changes stop the SRT stream: the picture is cut for ~10 s on
  every reader (stations included).
- Do not change image settings (DNR, gain…) for this test: they change the
  picture, not only the latency.

## 5. Running a series

From the repository root (`T=docs/mesures/tools`):

```bash
# 1. note the start position
P0=$(curl -s "http://192.168.105.51/cgi-bin/aw_ptz?cmd=%23APC&res=1"); echo $P0

# 2. one series = 4 out-and-back pans at speed code 65 (~40 s)
python3 $T/ptz_latency_probe.py 4 65 /tmp/series.json 2>/dev/null

# 3. lag between head speed and picture
python3 $T/ptz_latency_xcorr.py /tmp/series.json | head -1

# 4. put the camera back exactly (pan 4 hex, tilt 4 hex, speed 10, table 0)
curl -s "http://192.168.105.51/cgi-bin/aw_ptz?cmd=%23APS${P0:3:8}100&res=1"
```

Environment variables of the probe: `CAM` (camera IP), `SRC` (video URL,
default `srt://192.168.104.253:8890?mode=caller&streamid=read:cam1&latency=20000`),
`FMT` (ffmpeg input format when needed, e.g. `mpjpeg`).

Reference without the encoder: the camera's own MJPEG,
`SRC="http://<cam>/cgi-bin/mjpeg?resolution=320&framerate=30" FMT=mpjpeg`.

The first line of the xcorr output is the 5 best lags with their
correlation; the next lines show one move (frame differences every 20 ms and
the polled positions), useful to read the mechanical start and the ramp.

## 6. Comparing settings

1. **Reference first**: one or two series on the current settings, the same
   day. Series vary by ±10 ms within a session and up to 50 ms between
   sessions: never compare with a number from another day.
2. For each setting: change it (`tools/ue150_srt_settings.sh`), check the
   read-back, wait for the stream to be back (new `readyTime` in MediaMTX,
   the script waits for it), then **two series**.
3. Put the original settings back and run a **control series**: it must
   fall in the reference range, otherwise the conditions changed.

```bash
NETRC=~/.config/osmira-cam1.netrc $T/ue150_srt_settings.sh show
$T/ue150_srt_settings.sh set h265 50 20480     # codec, fps, kb/s
$T/ue150_srt_settings.sh mode srt_h264         # stream mode
```

UE150 (firmware V3.20) at 1920×1080: SRT H.265/H.264 accepts only 16 384,
20 480 and 24 576 kb/s at 50 fps; 1 024 to 14 336 kb/s at 25 fps. Each
codec has its own channel settings: after a mode change, check the frame
rate and bitrate of the new codec before measuring.

## 7. Reading the results, pitfalls

- Correlation < 0.9: something else moves in the shot, or the scene has no
  texture. Rerun; if it persists, point the camera at a textured scene.
- `frames 0` or an `IndexError` in xcorr: the series ran while the stream
  was down (MediaMTX still says `ready` for a moment after the camera
  stops). Wait for a new `readyTime`.
- `RCV-DROPPED` lines from ffmpeg during the first seconds: the PC's SRT
  receiver starting at 20 ms latency. Harmless, the first move is left out
  of the cross-correlation.
- The very first HTTP command of a run can take ~170 ms (connection
  warm-up): ignore it.
- The camera answers with `\r\n` line ends: strip `\r` before comparing.
- The absolute move back can leave a few position steps of difference
  (invisible on the picture).
- Other brands: replace `#PTS` / `#APC` by the brand's speed command and
  position query; the analysis stays the same as long as positions can be
  polled at ≥ 10 Hz.

## 8. What to write down

In a new note `docs/mesures/YYYY-MM-DD-<subject>.md` (English): camera,
firmware, stream mode and settings as read back, MediaMTX latency settings,
number of series, every series' lag and correlation, the control series,
what was restored, and anything that did not go as planned.

## 9. On site (to complete the picture)

High-speed video (phone at 240 fps, 1 frame ≈ 4 ms) of the gamepad, the
camera head and the Pi's screen in the same shot: stick → head start →
picture on the Pi. With an SDI/HDMI monitor on the camera next to the Pi's
screen, the gap between the two screens is encoder + network + Pi.
