# mediamtx — MediaMTX read through an agent

Python package `osmira_mediamtx`: the adapter of module `mediamtx` for the
Osmira agent (ADR 0019). Vocabulary: [glossary](../../docs/glossary.md).

A MediaMTX server is an instance of module `mediamtx`, declared in the Core
(page **Media servers**). Its API is read every few seconds for SRT
statistics and exposed paths (ADR 0010), in one of two ways, chosen per
server in that page:

| Mode | Who reads the MediaMTX API | Who opens the connection | Choose it when |
|---|---|---|---|
| **Direct** | the Core | Core → MediaMTX (port 9997) | the Core reaches MediaMTX (same network, NetBird) |
| **Through an agent** | the agent of the MediaMTX machine (this module) | agent → Core | the Core is far (VPS), or the API must stay local |

Through an agent, at each status (every 5 s) the adapter reads the local API
(`/v3/info`, `/v3/paths/list`, `/v3/paths/static-sources/get/<path>`,
`/v3/srtconns/list`, and only `srt` and `srtAddress` from
`/v3/config/global/get`: the rest may hold credentials) and sends the
answers as they are in the node status. The Core parses them with the same
code as in direct mode.

## Pulled paths (ADR 0027)

Through an agent, the adapter also keeps the **pulled paths** the Core asks
for in the instance configuration:

```json
"pulled_paths": [{"path": "cam6", "url": "srt://192.168.105.56:2020?latency=20"}]
```

MediaMTX keeps the paths added through its API in memory only: a restart, or
any edit of `mediamtx.yml`, removes them. At each status (every 5 s) and
right after the list changes, the adapter reads `/v3/config/paths/list`,
then adds (`add`) a missing path, replaces (`replace`) one whose URL changed
in the Core and deletes (`delete`) one no longer wanted. It **never changes a
path it did not add** (a path of `mediamtx.yml` with the same name is a
`conflict`, left alone) and never uses `patch`. What it applied is kept in
`pulled_paths.json` in the instance folder, so an agent restart changes
nothing. Stopping the agent removes nothing: the video goes on.

The status gains `pulled_paths` (per path: `state` = `ok`, `added`,
`readded`, `conflict` or `error`, with `error`, `readded` and
`last_readded`) and `configured_paths` (the names of the configured paths,
`null` when MediaMTX is unreachable). The URL may hold a passphrase: it is
never in the status or the logs. Without `pulled_paths` (a Core older than
ADR 0027), nothing is ever changed in MediaMTX.

The Core sends the API address (default `http://127.0.0.1:9997`) and the
credentials in the node configuration: nothing to set in `agent.toml`.

## Install on the MediaMTX machine (Windows 11 or Linux)

1. Install and start the agent (steps 3 and 4): the machine appears by
   itself on the **Nodes** page of the Core (ADR 0023). Then **Media
   servers** page: choose *Through an agent*, the node, and the SRT address
   the instances call (e.g. `192.168.1.20:8890`).
2. MediaMTX: the API must be on (`api: yes`); it may listen on the machine
   only (`apiAddress: 127.0.0.1:9997`).
3. Install [uv](https://docs.astral.sh/uv/) and get the code. Tested on
   Windows 10 Enterprise 2016 LTSB (PowerShell 5.1, no `git`, no `tar`);
   in PowerShell:

   ```
   [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
   irm https://astral.sh/uv/install.ps1 | iex
   Invoke-WebRequest https://github.com/krip-krip/osmira/archive/refs/heads/main.zip -OutFile osmira.zip
   Expand-Archive osmira.zip -DestinationPath .   # gives osmira-main\
   cd osmira-main\modules\mediamtx
   uv sync
   copy ..\..\agent\agent.toml.example ..\..\agent\agent.toml
   ```

   Open a new PowerShell after installing uv (so that `uv` is on the
   PATH). The TLS line is needed by older PowerShell. With `git`, `git clone
   https://github.com/krip-krip/osmira.git` does the same as the download.
   uv uses the Python already installed (3.11 or newer) or downloads one.
   In `agent.toml`: set `core_url` and `label` (the name of the node in the
   Core; default: the hostname). The `[osmiracam...]` tables are not used
   here and can stay.
4. Run the agent **from this folder** (it installs only the agent and this
   module; OsmiraCam needs `evdev`, Linux only):

   ```
   uv run osmira-agent -c ..\..\agent\agent.toml
   ```

   Ctrl+C stops it. Started from an SSH session, Windows ends the agent with
   the session: start it detached instead, e.g.
   `wmic process call create "cmd /c cd /d <folder>\modules\mediamtx && uv run osmira-agent -c ..\..\agent\agent.toml > <folder>\agent.log 2>&1"`.

The **Media servers** page then shows "agent of <node>" and the state:
reachable, or why not (node offline, module not installed on the node,
MediaMTX unreachable from the agent...). Starting the agent with Windows
(service) comes later. Measured on the bench: about 0.2 % of one core and
35 MB of memory for the agent.

On Windows the node figures (CPU, memory...) are not read yet: the agent
reads them in `/proc` (Linux).

## Development

```
cd modules/mediamtx
uv run pytest            # tests with a fake MediaMTX
uv run ruff check
uv run ruff format
```

CI: job `mediamtx` of `.github/workflows/ci.yml`, on Linux and Windows.
