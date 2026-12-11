# Architecture

Vocabulary: [glossary](glossary.md) — **a node hosts, an instance does, the
agent links**. Decision: [ADR 0019](decisions/0019-nodes-agents-modules-instances.md).

## Three separate paths

| Path | Route | Requirement | If OsmiraCore falls |
|---|---|---|---|
| **Video** | senders (cameras…) → (MediaMTX) → node (SRT) | lowest latency | goes on |
| **PTZ** | gamepad (DualShock 4…) → node → camera, directly | lowest latency | goes on |
| **Control** | OsmiraCore ↔ agent of each node (REST + SSE) | reliability, not real time | the node keeps its last configuration; tally/UMD frozen |

```
                    ┌──────────────── OsmiraCore (Linux, VPS or else) ───────────────┐
                    │ nodes · instances · sources · rights · matrix · tally · drivers │
                    │ web interface · REST API · SSE event stream (one per node)      │
                    └──────────────┬──────────────────────────────▲──────────────────┘
        config, select, tally, UMD │ SSE (pushed)                 │ REST (status, heartbeat)
                                   ▼                              │  the agent always connects
   ┌────────────────────────── Node "panelTest" (Raspberry Pi 4) ─┴──────────────────┐
   │ osmira-agent (Python, generic): Core client, saved config, node metrics,        │
   │   supervises each instance through the adapter of its module                    │
   │   └─ adapter osmiracam ─► instance "cam-op1" (module OsmiraCam)                 │
   │        ├─ camera control: inputs → mapping → controller → drivers ─────────────►│ PTZ cameras
   │        └─ osmiracam-player (C, local HTTP): N permanent HEVC/H.264 decodes →HDMI│
   └────────────────────▲────────────────────────────────────────────────────────────┘
                        │ SRT/H.265
                   MediaMTX ◄──── cameras (SRT)
```

Three independent contracts:

```
Core  ── generic REST + SSE (nodes, instances, events) ──► Agent
Agent ── Python interface ModuleAdapter ──────────────────► Adapter
Adapter ── the module's language (local HTTP, file, API) ─► Module
```

## Components

### OsmiraCore (Python, FastAPI) — `core/`
- Model ([data-model.md](data-model.md)): **sources** (ADR 0017: a stream
  received, media block; a camera has a control block too), **nodes**
  (machines: decoders, HDMI outputs), **instances** (a module on a node:
  outputs, enabled), **rights** per instance and source (decode, view,
  control), **gamepad profiles** and the profile/followed output of each
  instance (ADR 0016), the **drivers of the release** (ADR 0024), **catalogs**
  reported by the nodes, **tally and UMD** per source, **media servers**
  (instances of module `mediamtx`, read directly or through an agent).
- Computes the configuration of each node: its enabled instances, each with
  its configuration and version; checks the outputs of each node (its
  instances together; decoders are a window per instance, ADR 0022).
- Matrix (ADR 0009): chooses the source shown on each output of each
  instance; sent over SSE, executed by the instance. The gamepad can switch
  too (the last command wins).
- Supervision: status of each node every 5 s (with what each instance
  reports), node metrics, SRT statistics of both links (source → MediaMTX,
  MediaMTX → instance) read in the MediaMTX API and kept 7 days (ADR 0010):
  by the Core itself ("direct"), or sent by the agent of the MediaMTX machine
  ("through an agent", module `mediamtx`) when the Core cannot reach it.
- SQLite; Docker deployment later.

### osmira-agent (Python, generic) — `agent/`
- One per node, the only program that talks to the Core; knows no module.
- Fetches the node configuration, keeps it locally, follows the SSE stream,
  sends the status (heartbeat), the node metrics and the catalog.
- Finds the module adapters installed next to it (entry points
  `osmira.adapters`) and runs each instance through its adapter, each one
  supervised on its own (a failing instance is stopped safely and started
  again, the others go on).
- Routes the events: `select` to the instance it names, `tally`/`umd` to all,
  `state` split per instance; keeps local switches (gamepad) while the Core
  is unreachable.
- Runs on Linux and Windows (CI on both).

### mediamtx module (Python) — `modules/mediamtx/`
- Adapter only: on the MediaMTX machine (Linux or Windows), reads the local
  MediaMTX API at each status and sends the answers as they are (only `srt`
  and `srtAddress` from its configuration); the Core parses them like in
  direct mode. Chosen per server in the Core (media server form, from the Nodes page).
- Keeps the **pulled paths** the Core asks for (ADR 0027): adds them through
  the API, adds them again when a restart or an edit of `mediamtx.yml`
  removed them; never changes a path it did not add.

### OsmiraCam module (Python) — `modules/osmiracam/`
- **Adapter** (thin): builds the pieces, hands them the configuration and the
  events, reports the status. Stop: cameras first, then the player.
- **Decoding window** (ADR 0022): the instance may show any number of
  sources; the player decodes the shown source of each output and, for the
  output the gamepad follows, the previous and next ones (instant switch);
  a jump elsewhere keeps the picture until the new source is decoded.
- **Instance**: sources → player inputs (each keeps its input; only changed
  inputs are updated live), switch per output, tally and UMD pushed to the
  player and written in `osmiracam-player.conf`, checked against the player's
  `/status` at every heartbeat.
- **Camera control** (detail: `pilotage.md`, ADR 0015), four layers:
  - **inputs**: one module per device family (`evdev`: gamepads, first the
    DualShock 4 over USB; later MIDI, panels; ADR 0016) → generic events;
  - **mapping**: input profile from the Core (dead zone, curve, inversion,
    buttons) → generic actions (pan/tilt/zoom speed, focus, presets, source
    switch…);
  - **controller**: controlled camera, dead-man safety (stop when the device
    goes, when the controlled camera changes, when the instance or the agent
    stops);
  - **camera drivers**: one interface, one implementation per brand chosen by
    `control.driver`, described in the shared package `osmira-drivers`
    (ADR 0024). A common base handles the minimum gap between commands (only
    the last value goes), stop first, reconnection.
- **osmiracam-player** (C, `modules/osmiracam/player/`, ex-`ptzview`):
  - receives N SRT streams (MPEG-TS, HEVC or H.264, 4 by default, 1 to 16)
    and decodes them all the time in hardware (FFmpeg `+rpt`; HEVC: hwaccel
    `drm`, `rpi-hevc-dec`; H.264: `h264_v4l2m2m`, at most one H.264 1080p50
    among 4 streams on a Pi 4, ADR 0020; DRM PRIME frames, zero copy);
  - atomic DRM/KMS display: the chosen source on the primary plane (NV12
    SAND for HEVC, YUV420 for H.264, planes picked again when the format
    changes), tally/UMD/NO SIGNAL overlays on an ARGB plane above, redrawn
    only when they change;
  - switch = buffer change at the next refresh: 18 to 60 ms measured;
  - automatic reconnection of each input (about every 2 s); last picture
    frozen + "NO SIGNAL" on loss;
  - local HTTP API: `/status`, `/select/N`, `/output/M/select/N`,
    `/tally/N/off|pvw|pgm`, `/label/N`, `/input/N`;
  - several video outputs (1 to 4), one display thread per screen.

## Communication Core ↔ agent (ADR 0005, API: [api.md](api.md))

1. At start: `POST /api/nodes/<id>/announce` (id drawn by the agent, label
   from its settings: an unknown node is added, ADR 0023), then
   `GET /api/nodes/<id>/config` → node configuration with its versions;
   saved locally. Without the Core, the node starts on its saved
   configuration.
2. Permanent `GET /api/nodes/<id>/events` (SSE): `state` (at connection),
   `config_changed`, `select`, `tally`, `umd`.
3. `POST /api/nodes/<id>/status` every 5 s (status + heartbeat), and right
   after a switch.
4. `PUT /api/instances/<id>/outputs/<n>/selection` after a switch on the
   gamepad.
5. After a break: SSE reconnection; the configuration is fetched again if
   its version changed.

One API serves the agents, the web interface and future modules (a switcher
module will `POST /api/tally`).

## Known points of attention

- **Tally latency**: with a remote Core, tally crosses the Internet (a few
  tens of ms). A local relay per site may come later without changing the
  API.
- **Camera stop**: if the agent dies brutally (or the node loses power or
  network) in the middle of a move, the camera keeps moving: the FR7 and
  the CR-N300 have no watchdog, the UE150 is not measured yet. No stop is
  sent from outside (it would cut another operator, ADR 0026): an operator
  takes the camera back.
- **Decoding capacity**: 4 streams 1080p50 per Pi 4; probably 5–6 in 25p,
  then limited by CMA (see measurements).
- **Network**: the node must reach MediaMTX *and* the camera network.
