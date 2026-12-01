# 0020 — H.264 sources decoded in hardware by the player

- Status: Accepted
- Date: 2026-12-01

## Context
osmiracam-player was designed for HEVC: it takes FFmpeg's default decoder
with the `drm` hwaccel (`rpi-hevc-dec` on a Pi 4) and keeps only DRM PRIME
frames (zero copy to KMS). Some senders only offer H.264 in SRT (Sony FR7:
H.265 only over RTSP or NDI|HX), and the user wants any SRT/H.264 stream to
play. FFmpeg's default H.264 decoder is software: its frames were dropped.
Measurements: [2026-12-01-h264-decode-pi4.md](../mesures/2026-12-01-h264-decode-pi4.md).

## Decision
- The player decodes **HEVC and H.264**, **in hardware only**. The decoder is
  chosen per codec by name in `osmiracam-player.conf`: `h264_decoder`
  (default `h264_v4l2m2m`, block `bcm2835-codec` of the Pi 4) and
  `hevc_decoder` (default empty: FFmpeg's default decoder with `hwaccel`).
  Another board sets its own names; a missing name falls back to the default
  decoder.
- Any other codec is refused with a clear `last_error` ("codec non pris en
  charge"); `/status` gives `codec` and `decoder` per input, passed on to the
  Core by the agent.
- The display accepts any format a plane takes (NV12 SAND for HEVC, YUV420
  for H.264) and picks the planes again when the format of the shown source
  changes.
- The H.264 block of a Pi 4 alone holds about **75 frames/s of 1080p**
  (1×50p + 1×25p, or 3×25p; 2×50p is too much). Next to HEVC streams, one
  H.264 1080p50 costs about one HEVC stream: 3 HEVC + 1 H.264 hold at 50 fps,
  4 HEVC + 1 H.264 do not (HEVC falls to ~40 fps, inputs reconnect).
- The Core limits the H.264 decodes per node (`max_h264_decoders`, **1 by
  default**), on top of `max_decoders` (4 on a Pi 4), which counts every
  stream. A source counts when its codec is known: declared, else seen by
  its media server, else reported by an instance. A decode right beyond the
  limit is refused; one that exceeds it because the codec was learnt
  afterwards is kept and shown as a warning (Nodes and Rights pages).

## Rejected options
- **Software decoding as a fallback**: CPU of a Pi 4 too weak for several
  1080p streams, plus a copy to a KMS buffer: higher latency, more code in the
  player; the user wants hardware only.
- **Transcoding H.264 to HEVC upstream** (MediaMTX or else): MediaMTX does
  not transcode, and a transcoder adds latency and a machine; still possible
  outside Osmira for a sender the Pi cannot take.

## Consequences
- H.264 costs **1–2 frames more** than HEVC in the decoder (~40 ms against
  ~5 ms): HEVC stays the preferred codec when the sender offers it.
- Opening an H.264 decoder takes 120–160 ms: only felt at a (re)connection,
  never at a switch (permanent decoding, ADR 0002).
- `bcm2835-codec` can hang under overload (4 decodes at full speed): the
  kernel driver blocked until a power cut. The Core limit exists to stay away
  from it; to keep in mind during endurance tests.
