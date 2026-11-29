# Measurements — tally and UMD from the Core, on the bench (2026-11-29)

First end-to-end run of tally/UMD by SSE: Core (PR #54) on the PC
(`10.7.1.63:8000`), panelTest (agent of PR B + `ptzview`, DS4 over USB)
driving `cam3`. Commands sent with `POST /api/tally` and `POST /api/umd`
(same path as the Tally page). What `ptzview` shows was read from its
`/status` (`tally`, `label` per input), the DS4 light bar from
`/sys/class/leds/input4:{red,green,blue}/brightness`.

## Functional checks

| Step | `ptzview` | Light bar (r, g, b) |
|---|---|---|
| Start, everything off | all `off` | (0, 0, 96) blue |
| `cam3` (driven) → PGM | input 3 `pgm` | (255, 0, 0) red |
| `cam3` → PVW | input 3 `pvw` | (0, 255, 0) green |
| UMD of `cam3` = "PLATEAU LARGE" | input 3 label "PLATEAU LARGE" | green (unchanged) |
| `cam1` (not driven) → PGM | input 1 `pgm` | green: only the driven camera counts |
| UMD of `cam3` emptied | back to "CAM 3" | green |
| `cam3` → OFF | input 3 `off` | blue |

Agent log for each change: `cam3: tally pgm, UMD 'CAM 3'`.

## Outages

- **Core stopped** (`cam1` and `cam3` on PGM): after 12 s, `ptzview` still
  shows both on PGM, light bar red. The agent logs the lost event stream
  and keeps going.
- **Agent restarted while the Core is down**: every input `off` with its
  camera's label, light bar blue; `ptzview.conf` written the same way. No
  stale red (operator's choice).
- **Core started again**: event stream reconnected 0.9 s after the Core
  process started; the `state` event brought back `cam1` and `cam3` on PGM
  (kept in the Core's database) 30–60 ms later; light bar red.

## Latency of a tally change (measured on the Pi, one clock)

A script on the Pi sends `POST /api/tally` to the Core, then polls
`ptzview`'s `/status` every 2 ms until the input shows the new tally.
20 changes on `cam2` (PVW / OFF):

| | median | min | max |
|---|---|---|---|
| HTTP answer of the Core, seen from the Pi | 95 ms | | 232 ms |
| command → shown by `ptzview` | **103 ms** | 39 ms | 244 ms |

The same request from the PC to its own Core takes **6 ms**: the time is
spent on the network between the Pi and the PC. Ping Pi → PC: 4–191 ms
(average 98 ms); PC → Pi: 2–5 ms (average 2.8 ms). The PC is on **Wi-Fi**
(`wlp1s0`): its power saving delays packets arriving while it is idle. A
bench artefact (a production Core is wired or on a VPS), not changed here.
Once the event reaches the Pi, agent and `ptzview` add only a few ms.

## Checked by eye

The operator, at the Pi's screen, drove the tally and UMD from the Tally
page: red border when the shown camera is on air (PGM), green on PVW, UMD
text as typed; all as expected.

## Not checked

- Two stations decoding the same camera.
