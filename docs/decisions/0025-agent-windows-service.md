# 0025 — The agent as a Windows service (Shawl), node metrics on Windows

- Status: Accepted
- Date: 2026-12-11

## Context
The agent already runs on Windows (CI on `windows-latest`; on the bench, the
MediaMTX PC under Windows 10 1607 LTSB, module `mediamtx`). But:
- it is started by hand through `wmic` over SSH (otherwise Windows stops it
  when the session closes) and stopped by `taskkill /T /F`; nothing starts it
  again after a crash or a reboot;
- it has no log file: its output goes to a console nobody sees;
- the node metrics and machine information are read in `/proc` and `/sys`:
  on Windows they are empty (CPU, memory, network, processes, uptime, model,
  RAM 0).

Targets: Windows 10 from 1607 (LTSB 2016) and Windows 11, x64. No Windows
module drives a PTZ camera (none is planned): the dead-man stop does not
apply there.

## Decision
1. **The agent runs as a Windows service** (`OsmiraAgent`): starts with
   Windows without a session, independent of any user, started again when it
   crashes, `Restart-Service` over SSH. One agent per node, as everywhere.
2. **Service host: [Shawl](https://github.com/mtkennerly/shawl)** (MIT, one
   `.exe`, no runtime). On stop it sends Ctrl+C to the agent, which already
   stops cleanly on it; then it kills it after `--stop-timeout` (set to
   15 s instead of 3 s). Shawl restarts the agent when it exits with an error
   (`--restart-delay` 5 s); Windows' own recovery only restarts Shawl
   itself. Absolute paths everywhere (`--cwd`, `-c …\agent.toml`): a service
   starts in `C:\Windows\System32`.
3. **Account: Network Service** (outgoing connections to the Core and the
   local MediaMTX API are enough), with write access to the data folder only.
4. **Folders**: program in `C:\Program Files\Osmira\` (a self-contained
   Python with the workspace packages installed non-editable, exactly from
   `uv.lock`, plus Shawl); data in `C:\ProgramData\Osmira\` (`agent.toml`,
   `state\` with `node_id`, `logs\`), never touched by an update or removed
   by an uninstall: losing `node_id` would make a new node (ADR 0023).
5. **First installer: a PowerShell script** (install, update, uninstall),
   run as administrator. A `.msi` (WiX) and a notification-area icon may come
   later, each with its own ADR.
6. **Agent code, shared by every platform** (the Pi benefits too):
   - optional log file, rotated (`log_dir` in `agent.toml`,
     `RotatingFileHandler`, stdlib);
   - `state/status.json` written at each status (what goes to the Core, plus
     "Core reached" and the time of the last contact), for local tools;
     written to a temporary file then replaced, the replace retried if a
     reader holds the file (Windows).
7. **Node metrics on Windows with `psutil`** (BSD-3), declared for Windows
   only (`sys_platform == 'win32'`): the Pi does not install it, its Linux
   reading does not change. **Same report format**: neither the Core nor
   the web interface changes. CPU, memory, swap, uptime, network per
   interface (loopback left out), followed processes (name compared without
   `.exe`), CPU frequency; `load1`, `temp_c`, `throttled`, `cma_*` stay empty.
   Machine information read with `psutil` and `winreg` (stdlib): BIOS maker
   and model, CPU name, RAM, Windows edition, version and build ("Windows 11"
   when build ≥ 22000: the registry still says "Windows 10"; version from
   `DisplayVersion`, or `ReleaseId` before 20H2), IPv4 addresses of all
   interfaces. Tests: a fake `psutil` on Linux, a real run on `windows-latest`.

## Rejected options
- **A notification-area application only** (no service): needs an open
  session, stops at logoff or after a Windows Update reboot, one copy per
  session.
- **Scheduled task at boot**: no stop signal (only a kill), restart and
  status less clear than a service.
- **`pywin32` in the agent**: new dependency and Windows code in the generic
  agent. **NSSM**: no longer maintained. **WinSW**: slow development.
  **Servy**: young, heavy, with an interface we do not need.
- **Freezing the agent into an `.exe`** (PyInstaller…): breaks adapter
  discovery through entry points (package metadata) and often triggers
  antivirus false positives.
- **Rewriting the agent in Rust**: the agent only links (HTTP/SSE, files,
  supervision: 0.2 % of a core and 35 MB measured); adapters run inside its
  process (ADR 0019, decision 3), a Rust agent would push them out of
  process. To reconsider only if adapters leave the agent's process.

## Consequences
- New dependency `psutil`, Windows only; Shawl shipped by the install
  script, not in git (downloaded at a pinned version, checksum checked).
- **Windows shutdown** gives services only a few seconds: the agent may be
  killed before its 15 s. Acceptable without PTZ; to check on the bench with
  MediaMTX.
- Child processes of an instance are killed (`terminate()`) on Windows, not
  asked to stop (`process.py`): a future engine (OsmiraView) will need a
  stop command over local HTTP.
- A process started by the service runs in session 0 and **cannot show
  anything on screen**: the OsmiraView engine will have to run in the user's
  session (to decide in its ADR; LocalSystem may be needed then).
- A cloned disk or VM copies `node_id`: two machines with one id. To document
  in the install guide.
- The CI runs Windows Server: Windows 10 1607 and 11 are tested on the bench
  (results in `docs/mesures/`).
- Python patches mean a new installer run. The self-contained Python is not
  in the `PATH` and does not disturb another Python.
- Later, each with its ADR: `.msi` (WiX licence, version numbering, closing
  the icon during an update, hidden properties for future secrets), icon
  `osmira-tray`, code signing.
