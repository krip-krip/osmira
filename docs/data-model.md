# OsmiraCore data model

What the Core knows about the system. Vocabulary: [glossary](glossary.md);
nodes and instances: [ADR 0019](decisions/0019-nodes-agents-modules-instances.md).
Tables: `core/src/osmiracore/models.py`. The database (SQLite) is recreated
when the model changes, no migrations (ADR 0008).

Conventions:
- everything in code is in English: entities, fields, JSON, routes;
- **text identifiers** chosen by the user (`cam1`, `panelTest`, `cam-op1`):
  readable in `curl`, stable in the configurations;
- identifier format: letters, digits, `-` and `_`, 1 to 32 characters.

## Overview

```
Node 1───* Instance 1───* Right *───1 Source 1───1 SourceState (tally, UMD)
                    1───* Selection (output → source)
                    1───1 InstanceControl ───0..1 InputProfile
Node 1───1 NodeStatus, NodeCatalog      Node 1───* NodeMetric
Instance 1───* InstanceSample           Instance (mediamtx) 1───* Source (via media_server)
```

## Source (ADR 0017)

A source is a stream received in the system: a **media** block (how to
receive it) and a **control** block (how to drive it if it is a camera),
independent of each other (ADR 0006). Without a driver
(`control.driver` = `none`) the source is not a camera: it can be shown, not
driven.

| Field | Type | Example | Notes |
|---|---|---|---|
| `id` | text | `cam1` | fixed |
| `label` | text | `CAM 1` | shown name: the UMD text by default |
| **media** | | | |
| `media.type` | `srt` | `srt` | stream type; only SRT for now |
| `media.via` | `direct` \| `media_server` | `direct` | where the stream comes from: the sender itself (default) or a media server (ADR 0011) |
| `media.media_instance_id`, `media.path` | text | `mtx`, `cam1` | via `media_server`: an instance of module `mediamtx` and its path |
| `media.mode` | `caller` \| `listener` | `caller` | via `direct`: role of the receiving instance |
| `media.host`, `media.port` | text, integer | `192.168.105.51`, `2020` | via `direct` (host optional in listener) |
| `media.srt_url` | text | `srt://192.168.104.253:8890?mode=caller&streamid=read:cam1` | **effective** URL: computed, or imposed (override); no `latency=` |
| `media.latency_ms` | integer | `20` | milliseconds |
| `media.codec` | `hevc` \| `h264` \| empty | empty | empty = auto |
| `media.width` / `media.height` | integer \| empty | empty | empty = auto |
| `media.fps` | integer \| empty | empty | empty = auto |
| **control** | | | |
| `control.driver` | text | `panasonic_aw` | driver name (built into a module, or declarative, ADR 0018); `none` = no control |
| `control.host`, `control.port` | text, integer | `192.168.105.51`, `80` | |
| `control.username` | text | `admin` | optional |
| `control.password` | text | — | optional, **never returned** by the management API |
| `control.options` | JSON object | `{}` | driver settings, checked against the driver's description |

Codec, size and frame rate are **optional** ("auto"): instances play what
they receive and the Core shows the format **actually received** (reported
by online instances). A declared value becomes an expected one: a different
stream is flagged (`warnings`).

## Node (ADR 0019)

A machine of the system (a Raspberry Pi, a PC, a server). Its agent is the
only program that talks to the Core.

| Field | Type | Example | Notes |
|---|---|---|---|
| `id` | text | `panelTest` | the `node_id` of its `agent.toml` (hostname by default) |
| `label` | text | `Pi régie 1` | |
| `max_decoders` | integer ≥ 0 | `4` | streams decoded permanently, **all its instances together** (ADR 0002) |
| `max_h264_decoders` | integer ≥ 0 | `1` | among them, H.264 sources (ADR 0020); stored in table `node_limits` (no row: `1`) |
| `outputs` | integer ≥ 0 | `2` | physical video outputs (HDMI), shared by its instances |

A node that runs instances cannot be deleted. Its capacities cannot be
lowered below what its instances use.

- **NodeStatus**: last status received (`POST /api/nodes/{id}/status`):
  reception time (Core clock) and JSON payload, including what each instance
  reports. One row per node. Online while it is less than 15 s old.
- **NodeCatalog**: last catalog the node sent: `received_at`,
  `agent_version`, `payload` (adapters; drivers: name, label, capabilities,
  options; input types; gamepad models; declarative engines). Updated by
  every status that carries one; a status without it does not erase it.
  Used by the driver menu of the Sources page, to check `control.options`,
  and for warnings (driver unknown on the node of an instance allowed to
  drive the source).
- **NodeMetric**: one row per status (5 s): CPU, load, frequency,
  temperature, Pi power/throttling flags, RAM, swap, CMA, disk, uptime,
  CPU and memory of the agent, `processes` (JSON: the programs the modules
  run, e.g. `osmiracam-player`), network per interface (JSON). Purged after
  7 days with the other samples.

Later: `site_id`, access token (hashed in the Core, sent by the agent).

## Instance (ADR 0019)

A running copy of a module, e.g. the OsmiraCam instance `cam-op1` ("poste
cadreur" in the interface) on a node, or the MediaMTX server `mtx` (module
`mediamtx`, "media server" in the interface).

| Field | Type | Example | Notes |
|---|---|---|---|
| `id` | text | `cam-op1` | **unique in the whole system** |
| `label` | text | `Cadreur 1` | |
| `module` | `osmiracam` \| `mediamtx` | `osmiracam` | cannot change after creation |
| `node_id` | text or empty | `panelTest` | the node that runs it; empty: an instance the Core reaches itself (only `mediamtx`) |
| `outputs` | integer | `1` | video outputs it uses (destinations of the matrix), taken from the node's: ≥ 1 for `osmiracam`, 0 for `mediamtx` |
| `enabled` | boolean | `true` | a disabled instance is not sent to its node (nor read by the Core) |
| `settings` | JSON | | settings of the module: none for `osmiracam`; see below for `mediamtx` |

The sum of the `outputs` of the instances of a node must fit in the node's
`outputs`; moving an instance to another node checks its outputs and its
decoders there. Only `osmiracam` instances receive sources: rights, matrix,
gamepad.

Settings of a `mediamtx` instance (a MediaMTX server, ADR 0010): `api_url`,
`srt_address` (host:port the instances call, ADR 0011), `api_username`,
`api_password` (write only). It cannot be deleted while sources use it. It
is read **directly** by the Core (`node_id` empty: `api_url` required,
`srt_address` defaults to the API host and port 8890) or **through the
agent** of its node (`api_url` as seen from there, default
`http://127.0.0.1:9997`; `srt_address` required). It uses no decoder and no
output of its node.

## Right (an instance's right on a source)

One row per instance × source. No row = no right.

| Field | Type | Notes |
|---|---|---|
| `instance_id`, `source_id` | text | key |
| `position` | integer ≥ 1 | source order on the instance (cam1…camN of `osmiracam-player`); unique per instance |
| `decode` | boolean | the instance receives and decodes the stream permanently; **counts in the node's `max_decoders`** |
| `view` | boolean | the operator may show it; implies `decode` (ADR 0002: only a decoded stream can be shown) |
| `control` | boolean | the operator may drive it; implies `view` |

Checked on save: `view` ⇒ `decode`, `control` ⇒ `view`; `decode` rights of
all the instances of the node ≤ its `max_decoders`, and those of H.264
sources ≤ its `max_h264_decoders` (codec declared, seen by the media server
or reported by an instance; unknown codecs do not count, and a codec learnt
afterwards that exceeds the limit is shown as a warning on the Nodes and
Rights pages); `position` unique per instance.

Later: displayed source and controlled camera kept apart, taking control and
arbitration between operators.

## Selection (source shown on an output, ADR 0009)

State, not configuration: it does not change the configuration version.

| Field | Type | Notes |
|---|---|---|
| `instance_id`, `output` | text, integer | key: one output of an instance (1…`outputs`) |
| `source_id` | text | the chosen source; the instance needs the `view` right |

No row = no choice from the Core (the instance shows its first viewable
source). Removed when the `view` right goes, the source is deleted or the
output no longer exists.

## InstanceControl (gamepad of an instance, ADR 0016)

One row per instance with a setting: `profile_id` (NULL = the module's
built-in profile; a deleted profile goes back to it), `output` (video output
whose camera the gamepad drives). No row = built-in profile, output 1.

## InputProfile (gamepad profile, ADR 0016)

Profile library: `id`, `label`, `gamepad` (gamepad model of the Core,
`ds4`), `data` (JSON): `match` (input module and USB ids), `long_press_s`,
`rumble` (on camera error, preset stored, preset recalled; each off by
default), `axes` (action, dead zone, curve, inversion, max speed =
sensitivity, stick or trigger; or source switch for the D-pad) and
`buttons` (preset, previous/next/n-th source, stop, autofocus, speed). Same
format as OsmiraCam (`modules/osmiracam/src/osmiracam/control/mapping.py`),
checked by the Core (`ProfileData`). Gamepad models (controls, drawing,
default profile): `core/src/osmiracore/gamepads/`.

## Driver (declarative camera driver, ADR 0018)

`name`, `label`, `definition` (JSON, format `docs/drivers/declarative.md`).
Sent with the control block of the sources that use it.

## SourceState (tally and UMD of a source)

| Field | Type | Example | Meaning |
|---|---|---|---|
| `source_id` | text | `cam1` | key, deleted with the source |
| `tally` | `off` \| `pvw` \| `pgm` | `pgm` | |
| `umd` | text or empty | `PLATEAU LARGE` | forced UMD text; empty: the source's label |

Runtime state like Selection: no row = tally `off` and the source's label.
Set by the Tally page or a module (switcher) through `POST /api/tally` and
`POST /api/umd`, pushed over SSE to the nodes whose instances decode the
source. Not part of the versioned configuration. Several sources may be on
PGM.

## SrtSample (ADR 0010)

- **SrtSample**: one reading per link every 5 s, kept 7 days: `ts`,
  `media_instance_id` (the `mediamtx` instance), `link` (`source` | `instance`), `path`, `source_id`,
  `instance_id`, `connection_id`, `remote_addr`, `rtt_ms`, `mbps`,
  `link_capacity_mbps`, `packets`, `packets_lost`, `packets_retrans`,
  `packets_dropped`, `buffer_ms`. No foreign keys: history outlives deleted
  sources and instances.

## InstanceSample (what an instance receives)

One row per received source in each node status (every 5 s), plus one per
instance for its node's figures (`source_id` empty: temperature, free CMA).
Fields: `ts`, `instance_id`, `source_id`, `via_instance_id` and `via_path` (how
the source arrived then; empty = direct), `state`, `fps`, `mbps`, `width`,
`height`, `connects`, `decode_errors` (cumulative since the player started),
SRT seen by the instance (ADR 0013, cumulative since the connection):
`srt_rtt_ms`, `srt_mbps`, `srt_bandwidth_mbps`, `srt_latency_ms`,
`srt_buffer_ms`, `srt_packets`, `srt_lost`, `srt_retrans`, `srt_dropped`,
`srt_belated`; `temp_c`, `cma_free_mb`. Purged with the SRT samples (7 days).
The only statistics of direct links; for links through a media server, it
completes the sender's view (MediaMTX).

## Configuration of a node

Computed on demand (`GET /api/nodes/{id}/config`), not stored. It lists the
node's **enabled** instances, each with its module, its configuration and
the **version** of that configuration; the node has a version too. Example:
[api.md](api.md).

- An OsmiraCam instance's configuration has, per decoded source, the
  **media** block and, only for the sources the instance may control (and a
  driver other than `none`), the **control** block with its credentials;
  and the **input** block: output followed by the gamepad and its profile
  (`null`: the built-in profile).
- **Versions** are `sha256:` + the SHA-256 of the canonical JSON: an
  instance's version changes when something it uses changes, and only then;
  the node version covers the node and the versions of its instances.

No global limit on the number of sources: only the `max_decoders` of each
node limits what it receives.

## Planned

- **Site**: `id`, `label`, MediaMTX address, camera network; media and
  control addresses depending on the site of the node.
