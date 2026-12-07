# Decoding window on panelTest (ADR 0022) — 2026-12-07

## Setup

- Node panelTest (Raspberry Pi 4, 1 GB), instance `cam-op1`, 2 outputs
  (output 2 not connected, it shows cam1), gamepad on output 1.
- 8 sources with Picture: cam1…cam5 (HEVC 1080p50), cam6 and cam7 (H.264),
  fr7 (unreachable: MediaMTX rejects the read).
- Core on the bench branch (E + `feat/decoding-window`), agent with the
  window (`window = 3`, `jump_timeout_s = 5`). Player unchanged.
- Switches from the gamepad (operator) and from the Core
  (`PUT /api/instances/cam-op1/outputs/1/selection`). No camera moved.

## Results

| Switch | Measured | Notes |
|---|---|---|
| next / previous inside the window | 17 to 60 ms (player, request → picture) | as before ADR 0022 |
| jump outside the window, HEVC | 240 to 470 ms (agent: load → switch) | the picture stays meanwhile; then the input connects (~60 ms) and waits for a key frame |
| jump to an unreachable source | 4 ms then NO SIGNAL; 560 ms when the input showed the same error before | see "stale state" below |
| window move after a switch | the input leaving the window reconnects in 60 to 150 ms | only that input |

Resources during the tests: CMA free 98 to 122 MB, RAM available
420 to 480 MB, 66 to 74 °C.

## Defects found and fixed

Right after `/input/N`, the player reports for about 50 to 90 ms what it
knew about the previous source of that input (state `streaming`,
`last_error`, `codec`), until it reconnects. The agent took that for the
new source:

1. a jump switched after 80 ms on a stale `streaming`: the previous source's
   picture showed briefly under the new label;
2. a reachable source (cam2) was taken as unavailable because of the error
   left by fr7 on the same input: the switch went to NO SIGNAL at once;
3. the codec of the previous source was learnt for the new one (cam7 seen
   as HEVC), so two H.264 sources could enter the window.

Fix (agent only, player unchanged): before changing an input, the agent
notes its `connects` count and `last_error`; until `connects` changes, what
the player says about that input is not about the new source. The same
error message is taken as the new source's own after 0.5 s.

## Open point

A jump from an H.264 source to another H.264 source keeps the first on
screen while the second loads: two H.264 decodes for about half a second
(ADR 0020 allows one). No hang was seen on panelTest. The codec of cam6 and cam7 is not declared in the Core: the agent
learns it only once it has decoded them.
