# The agent as a Windows service

Decision: [ADR 0025](../../docs/decisions/0025-agent-windows-service.md).
Windows 10 (from 1607) and Windows 11, x64.

`install.ps1` installs the agent as the service **OsmiraAgent**: started with
Windows without an open session, as Network Service, hosted by
[Shawl](https://github.com/mtkennerly/shawl). A stop sends Ctrl+C to the
agent (its instances are left safe); a crash is followed by a restart 5 s
later.

| Folder | Content | Update | Uninstall |
|---|---|---|---|
| `C:\Program Files\Osmira` | a Python of its own, the agent and the module (copied, exactly from `uv.lock`), `shawl.exe` | replaced | removed |
| `C:\ProgramData\Osmira` | `agent.toml`, `state\` (with `node_id`), `logs\` | kept | **kept** |

Losing `state\node_id` would make the machine a new node in the Core
(ADR 0023): the data folder is never removed by the script.

## Install

Needs: administrator rights, [uv](https://docs.astral.sh/uv/), internet
(Python, packages, Shawl), and a copy of the repository (a zip of a release
is enough, no git). In an administrator PowerShell, from that copy:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\agent\windows\install.ps1 install -CoreUrl http://10.7.1.211:8000 -Label "MV control 1"
```

An agent started by hand until now: stop it first, then take its settings
and state (the node keeps its id):

```powershell
.\agent\windows\install.ps1 install -ImportFrom C:\Users\me\osmira\agent
```

`agent.toml` is only written at the first install (`state_dir = "state"`,
`log_dir = "logs"` set). Later, edit `C:\ProgramData\Osmira\agent.toml`
(UTF-8) and restart the service.

`-Package` chooses the module installed with the agent (default
`osmira-mediamtx`); `-ShawlZip` gives a Shawl zip already downloaded (its
SHA-256 is checked anyway); `-Uv` gives `uv.exe` if it is not found.

## Use

```powershell
.\agent\windows\install.ps1 status       # service, Core reached, last log lines
Restart-Service OsmiraAgent              # also over SSH, as administrator
Get-Content C:\ProgramData\Osmira\logs\agent.log -Tail 50 -Wait
```

`logs\` also holds Shawl's own log (`shawl_for_OsmiraAgent_*.log`: start,
stop, restarts, and the agent's console output).

## Update and uninstall

```powershell
.\agent\windows\install.ps1 update       # from a newer copy of the repository
.\agent\windows\install.ps1 uninstall    # C:\ProgramData\Osmira is kept
```

## Good to know

- Windows gives services only a few seconds when it shuts down: the agent
  may be killed before the end of its stop. No Windows module drives a PTZ
  camera, so nothing is left moving.
- A cloned disk or virtual machine copies `state\node_id`: delete it on the
  clone before its first start, or both machines are one node in the Core.
- CI: job `windows-service` runs `test-service.ps1` on `windows-latest` with
  Windows PowerShell 5.1 (install, Ctrl+C stop, restart by Shawl after a
  kill, update, uninstall). Windows 10 1607 and 11 are checked on the bench.
