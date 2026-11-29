# Measurements — PTZ command to picture latency (2026-11-29)

Operator's feeling while driving with the DS4: too much delay between moving
the stick and seeing the picture move. Goal: split that delay between the
control path and the video path, remotely (nobody next to the cameras, no
monitor on the camera's SDI/HDMI output).

## Setup

- Camera `cam1`: Panasonic AW-UE150, `192.168.105.51`, SRT/H.265 listener
  (`docs/environnement-de-test.md`), MediaMTX v1.21.4 on `192.168.104.253`.
- Measured from the PC (`10.7.1.63`), on a single clock (`time.monotonic()`),
  with `tools/ptz_latency_probe.py` then `tools/ptz_latency_xcorr.py`.
- Agent and `ptzview` running on panelTest, gamepad not touched during the
  runs (the agent sends nothing when the gamepad is idle).
- Only `#PTS` speed/stop and `#APC` position queries were sent; no preset
  command. The camera was put back to its start position at the end
  (`#APS82138117100`, read back `aPC82138117`).

## Method

Full procedure: `protocol-ptz-to-picture-latency.md`.

For each move the script:
1. sends `#PTS6550` (pan right, about 0.3 of full speed) or `#PTS3550`
   (back left), and stops with `#PTS5050` after 1 s;
2. polls `#APC` (pan/tilt position) every 64 ms, within the camera's 40 ms
   minimum gap: first changed value = mechanical start;
3. reads the video with ffmpeg (`-fflags nobuffer -flags low_delay
   -threads 1`), scaled to 160×90 grey; the mean absolute difference between
   consecutive frames measures picture motion.

The video lag is the shift that best aligns the head speed (from the polled
positions) with the picture motion, over all moves except the first one
(cross-correlation, 5 ms steps). Detecting a threshold on each move was not
reliable: at a slow pan the first frames barely change.

Runs: 4 out-and-back pairs on the SRT stream through MediaMTX (8 moves),
then 3 pairs on the camera's own MJPEG stream
(`/cgi-bin/mjpeg?resolution=320&framerate=30`, received at ~25 fps).

## Results

| Step | Measured | Notes |
|---|---|---|
| Command acknowledged (`#PTS…` HTTP answer) | ~25 ms (23–57) | first command of the run: 172 ms |
| Mechanical start after the command | ~75 ms (75–108) | ±64 ms (polling step) |
| Acceleration ramp to the requested speed | ~200 ms | position steps grow from 5 to 34 per poll |
| Stop command → head still | 75–160 ms | |
| **Head motion → picture on the PC, SRT via MediaMTX** | **~400 ms** | correlation 0.97 |
| Head motion → picture on the PC, camera MJPEG | ~200 ms | correlation 0.97, ±20 ms (25 fps) |

Same lag at the stop: in one move the head stops between 1.04 and 1.18 s
after the command, the picture between 1.57 and 1.59 s.

Stream as received (`ffprobe`): HEVC Main, 1920×1080, 50 fps,
`has_b_frames=0`, one reference frame, `IPPP…` with one I frame per second
(GOP 50), PTS = DTS. The decoder has nothing to reorder.

MediaMTX → reader legs (`/v3/srt/conns/list`): TSBPD 20 ms both ways,
RTT 4.5–5.4 ms. The camera → MediaMTX leg is set to 20 ms as well
(`paths.cam1.source … latency=20`). SRT and network account for about
50 ms of the ~400 ms.

At the start of each reading, the PC's SRT receiver dropped late packets
(`RCV-DROPPED`, "delayed for 20–137 ms") for about 6 s while ffmpeg was
starting. The moves start after 4 s plus 2 s, and the first move is left out
of the cross-correlation.

## Conclusions

- **The video path is the main contributor**: ~400 ms from the real head
  motion to the picture, against ~100 ms for the control path (wait for the
  40 ms slot, HTTP, mechanical start) plus the camera's ~200 ms ramp.
- The remaining ~350 ms of the video path are **inside the camera**
  (capture, image processing, H.265 encoding, TS muxing). Even the camera's
  simple MJPEG output is ~200 ms behind.
- Expected from the stick to the first visible motion on screen: about
  500 ms, before the Pi's own decoding and display are counted.
- Adding timestamps to the agent's control path would split only a few tens
  of ms: not the priority.

## Not measured

- The Pi side (`ptzview` decoding, display at 50 Hz). It needs a high-speed
  video of the Pi's screen next to the camera or its SDI monitor, on site.
  The PC's ffmpeg decoding stands in for it here.
- Real glass-to-glass latency (on site, with a clock in front of the camera).

## Next steps

1. UE150 streaming settings: a low-latency encoder mode if the firmware has
   one; compare with RTSP H.264 and NDI HX2. Each change interrupts the
   camera's picture; measure again with the same scripts.
2. The camera's pan/tilt acceleration ramp, for a faster perceived start.
3. On site: high-speed video of the stick, the camera head and the Pi's
   screen in the same shot.
