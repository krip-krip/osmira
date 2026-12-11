# Measurements — the agent as a Windows service (2026-12-11)

First bench run of `agent/windows/install.ps1` (ADR 0025, step 3) on the
MediaMTX PC, before the pull request was merged.

## Setup

- MediaMTX PC: Windows 10 Enterprise 2016 LTSB (1607, build 14393),
  Windows PowerShell 5.1, uv 0.13.11; Intel i9-9900K, 32 GB. The session of
  its local user opens automatically at boot.
- Before: the agent (module `mediamtx`, node `node-shp4mu`) started by hand
  with `wmic` from an extracted copy of the repository; MediaMTX itself
  not running that day (no stream involved).
- Dev Core on the bench, reached through NetBird.
- Installed from an extracted copy of the branch, over SSH in an
  administrator account:
  `install.ps1 install -ImportFrom <old agent folder>` after stopping the
  hand-started agent.

## Results

| Check | Result |
|---|---|
| Install (own Python 3.13.18, agent + module from `uv.lock`, Shawl 1.9.0, SHA-256 checked) | OK, about 1 min |
| Same node in the Core (`state\node_id` taken over) | OK, `node-shp4mu`, online at once |
| Service account | `NETWORK SERVICE` |
| `Restart-Service OsmiraAgent` | 0.5 s; log "stopping" (Ctrl+C from Shawl, clean stop), then started again |
| Agent killed (`Stop-Process -Force`) | started again by Shawl after 6.1 s (5 s delay + start) |
| Windows restarted | agent stopped cleanly at shutdown ("stopping" in its log); node offline 40 s; service started 10 s after boot, in session 0; first announce failed (network not ready yet), next one 10 s later OK |

## Notes

- Each agent shows as two `python.exe`: the `python.exe` of a virtual
  environment on Windows starts the real interpreter. Shawl stops both.
- The automatic logon of this PC means a boot **without** any open session
  was not seen here. The agent does not depend on it (service started by
  Windows, session 0); to see on a machine without automatic logon.
- The stop at Windows shutdown fitted in the few seconds Windows gives
  services, with one instance (`mediamtx`).
- Found and fixed before this run, by the CI job `windows-service`:
  `uv pip` installed the agent as editable (workspace sources) — now
  `--no-sources`; `agent.toml` was read in the Windows encoding — now
  UTF-8, with or without BOM, and still the Windows encoding with a warning.
- Still to do: Windows 11.
