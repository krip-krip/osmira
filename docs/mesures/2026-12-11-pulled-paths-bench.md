# Measurements — pulled sources on the bench (2026-12-11)

First bench run of ADR 0027 steps 1 and 2 ([ADR](../decisions/0027-mediamtx-pulled-paths.md)):
the Core asks for a pulled path, the agent of the MediaMTX machine adds it
and adds it again when MediaMTX lost it.

## Setup

- Dev Core on `main` (55ee649), database upgraded with
  `ALTER TABLE sources ADD COLUMN media_pull_url VARCHAR` (backup taken
  before).
- MediaMTX PC: agent service updated to `main` with `install.ps1 update`
  (module `mediamtx` 0.2.0); MediaMTX v1.21.4 started by hand, paths
  `cam1`–`cam5` in `mediamtx.yml`. Media server "MediaMTX@Breteuil"
  (`ins-xdzrkc`), read through the agent.
- Cameras switched off: the test path pulls from `192.168.105.99`, an
  address with no device (no stream, and never a second caller on a real
  camera). Only paths and states are checked, not the picture.

## Results

| Check | Result |
|---|---|
| Agent reports after the update | `configured_paths` = `cam1`–`cam5`, `pulled_paths` = `{}` |
| Pulled source on `cam1` (a path of `mediamtx.yml`) | refused, `409`: "path cam1 is in the MediaMTX configuration…" |
| Pulled source `osmira-bench` created through the API | path added in MediaMTX **within 1 s** (`config_changed`), `source` as sent, `sourceOnDemand: false` |
| Core view (`/mediamtx/paths`) | `osmira-bench` origin `osmira`, state `ok`; `cam1`–`cam5` origin `mediamtx` |
| Path added to `mediamtx.yml` (hot reload) | `osmira-bench` gone, back **3.4 s** later |
| `mediamtx.yml` written back (hot reload) | gone again, back **3.1 s** later |
| Core view after the two reloads | state `ok`, `readded` 2, time of the last readd |
| MediaMTX during the test | not restarted (`started` unchanged); `mediamtx.yml` back byte for byte (hash checked) |
| Source deleted | path removed from MediaMTX at once; agent's `pulled_paths.json` empty |

Times include the 0.7 s the test script waited before its first look:
the agent adds a lost path at its next status (every 5 s), so at worst
about 5 s.

## Not measured

- The picture: how long a real pulled SRT source takes to come back after
  a reload removed it (cameras off).
- Whether a hot reload disturbs the streams of the paths it does not change.
