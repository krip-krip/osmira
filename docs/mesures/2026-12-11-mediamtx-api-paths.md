# Measurements — MediaMTX paths changed through its API (2026-12-11)

Can Osmira add and remove pulled paths through the MediaMTX API, and do
they last? Input for [ADR 0027](../decisions/0027-mediamtx-pulled-paths.md).

## Setup

- MediaMTX PC (Windows 10), MediaMTX **v1.21.4**, API on port 9997, called
  from the PC itself (`127.0.0.1`) over SSH with PowerShell.
- MediaMTX started by hand in the desktop session (not a service), from its
  folder, with `mediamtx.yml` there: paths `cam1`–`cam5` pulled from the
  UE150s (`srt://192.168.105.5x:2020?latency=20`).
- Test paths: `osmira-test`, `osmira-api-test` (pulled from cam1,
  `sourceOnDemand: yes`: no reader, so no connection to the camera) and
  `osmira-yml-test` (the same, written in the file). Never a change to
  `cam1`–`cam5`.
- `mediamtx.yml` copied off the PC before, restored byte for byte after
  (SHA-256 checked); no file left on the PC.

## Test 1 — API changes, then a restart (21:03)

| Check | Result |
|---|---|
| `POST /v3/config/paths/add/osmira-test` | 200, in `config/paths/list` at once; runtime path `srtSource`, not ready (on demand, no reader) |
| `PATCH /v3/config/paths/patch/osmira-test` | 200 |
| `cam1` during these calls | still ready |
| `mediamtx.yml` after the calls | unchanged (same hash, same date) |
| Restart of MediaMTX (process stopped, started again from its folder) | API answers again after ~1 s |
| Paths after the restart | `cam1`–`cam5` only: **`osmira-test` is gone** |
| Cameras after the restart | ready again 15–20 s later (the UE150 probably keeps the dead SRT connection until its timeout); panelTest read cam2, cam4, cam5 again by itself |

The restart over SSH went through a one-off scheduled task (interactive
logon, working folder = the MediaMTX folder), removed afterwards, so that
MediaMTX ran in the desktop session again.

## Test 2 — edit of `mediamtx.yml` (hot reload) and name collisions (21:11)

| Step | Configured paths | `started` (`/v3/info`) |
|---|---|---|
| Start | `cam1`–`cam5` | 21:03:59 |
| API `add osmira-api-test` | + `osmira-api-test` | unchanged |
| `osmira-yml-test` added to the file, 5 s later | + `osmira-yml-test`, **`osmira-api-test` gone** | unchanged (no restart) |
| API `add osmira-yml-test` (name in the file) | **400**, empty body | |
| API `patch osmira-yml-test` (`sourceOnDemandCloseAfter: 7s`) | **200**, applied (7s) | |
| API `add osmira-api-test` again | 200 | |
| Original file written back, 5 s later | `cam1`–`cam5`: **`osmira-api-test` gone again** | unchanged |

## Conclusions

- Paths added through the API are applied live but kept **in memory only**:
  lost at a restart **and at any edit of `mediamtx.yml`**, even one that
  restores the file. A hot reload does not change `started`: watching
  `/v3/info` does not reveal it; the list of paths does.
- `add` never overwrites a path of the file; `patch` does, silently.
- No endpoint starts, stops, restarts or reloads the process.

## Not measured

- Whether a hot reload disturbs the streams of paths it does not change:
  the cameras were switched off by the time of test 2 (not reachable beyond
  the relay `192.168.104.252`).
- How long a pulled SRT source takes to come back after it was removed by
  a reload (rather than by a restart).
