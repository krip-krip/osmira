# 0019 — Nodes, agent, modules, instances

- Status: Accepted
- Date: 2026-11-30

## Context
`station` mixes two things: **the machine** (the Pi: hostname id, CPU,
temperature and CMA metrics, `max_decoders`, token) and **the role** (the
OsmiraCam position: outputs, rights on sources, gamepad profile, matrix).
Likewise `osmiracam_agent` does two jobs: talking to the Core (config, SSE,
heartbeat, metrics) **and** driving cameras (gamepad, controller, drivers,
`ptzview`).

This will not hold when OsmiraView (multiview) arrives, on the same Pi or
elsewhere — first on **Windows 11 on a PC with a GPU** — nor when modules run
next to MediaMTX.

## Decision
Vocabulary: [`docs/glossary.md`](../glossary.md) (core, node, agent, module,
instance, adapter, engine, player, device, driver, source, output).

1. **One agent per node**, generic. OsmiraCam-specific code leaves the agent.
2. **Adapters**: the agent only knows the `ModuleAdapter` interface (catalog,
   start, apply_config, handle_event, status, stop — `stop` must leave a safe
   state, e.g. PTZ stop). Adding a module touches neither the agent nor the
   heart of the Core (same principle as drivers, ADR 0006). The interface
   lives in the agent package; modules depend on the agent, **never the
   reverse**. Adapters are discovered without hard-coded imports (Python entry
   points, group `osmira.adapters`, proposed; confirmed at step 3). Adapters
   are thin: business logic (PTZ controller, dead-man stop, drivers) stays in
   the module. Each instance is supervised separately: one crashing instance
   does not bring the others down.
3. At first, the OsmiraCam adapter loads the OsmiraCam code **in the agent's
   Python process**. The boundary is in the code (separate packages, one-way
   dependencies), not yet between processes. The player stays a separate
   process driven over local HTTP.
4. The term is **instance** (chosen among instance / unit / service / app).
5. The Core database is **recreated** (no migration), as for ADR 0017.
6. **MediaMTX, both paths**: a `mediamtx` adapter on the agent side by default
   (an agent on the MediaMTX machine opens the connection to the Core, useful
   when the Core is on a VPS); the Core-side adapter is kept for a MediaMTX the
   Core can reach directly (current behaviour of ADR 0010).
7. The **repository is reorganised by concept** (`core/`, `agent/`,
   `modules/osmiracam/`, `modules/mediamtx/`…), CI included.
8. **`ptzview` becomes `osmiracam-player`**, an engine of OsmiraCam only, not a
   shared engine. OsmiraView will have its own engine (GPU decoding and
   composition). What modules share are **contracts** (adapter shape,
   reception of sources/tally/UMD, SRT stats format), not engine code.
   Existing ADRs and measurements keep the name `ptzview`.

Three independent contracts:

```
Core  ── generic REST + SSE (nodes, instances, events) ──► Agent
Agent ── Python interface ModuleAdapter ──────────────────► Adapter
Adapter ── the module's language (local HTTP, file, API) ─► Module
```

The Core decides which instances run on which node. The agent announces the
adapters it has in its catalog; an instance whose module has no adapter on
that node is flagged (warning), not started.

**Unchanged**: video goes senders → (MediaMTX) → node, PTZ goes node → camera,
never through the Core; PTZ commands are speeds and any loss or stop sends a
**stop**; Core ↔ agent is REST + SSE and the agent always initiates (no MQTT);
if the Core falls, nothing stops — the agent keeps each instance's last config.

## Rejected options
- **One agent per module**: several programs per node talking to the Core,
  each with its own connection, cache, metrics and token; node resources
  (decoders, HDMI outputs) would have no single owner.
- **Keep `station`**: the word names a role, not a machine, and cannot cover
  a MediaMTX server or a Windows multiview PC.
- **unit / service / app**: "service" clashes with systemd and Windows
  services, "app" with the web interface, "unit" with systemd units.
- **One video engine shared by OsmiraCam and OsmiraView**: the player is tied
  to Linux KMS / DRM PRIME, OsmiraView targets Windows with a GPU.
- **Database migration**: no production data yet; recreating is simpler.

## Consequences
- Done in six steps, one pull request each, the system working after each:
  1. vocabulary and this ADR; 2. repository moves only; 3. generic agent +
  OsmiraCam adapter, `ptzview` renamed `osmiracam-player` (Core unchanged);
  4. Core in nodes + instances (database recreated), agent on `/api/nodes/...`,
  architecture, data model and API docs rewritten in English; 5. MediaMTX
  module (ADR 0010 completed or superseded); 6. bench test.
- Completes ADR 0005 (stations become nodes + instances; one SSE stream per
  node, events carry their instance), ADR 0006 (adapters follow the driver principle) and
  ADR 0015 (the catalog is reported per node, with its adapters).
- The generic agent must run on **Windows** (paths, signals and clean stop,
  process supervision, Windows service later). Linux-only parts (evdev, udev,
  Pi system info, KMS) stay in modules or behind a platform check.
- Done (2026-12-01): steps 1–6 (PRs #60–#66, #71, #72, and the bench
  [2026-12-01-bench-adr0019-step6](../mesures/2026-12-01-bench-adr0019-step6.md)).
  MediaMTX is read directly by the Core or through the agent of its machine,
  per server. Left: remove `legacy.py` (migration of the old Pi agent).
- Open points, settled in plan mode at steps 3–4 (2026-11-30):
  - `instance_id` is chosen by the user, same format as the other ids, and
    **unique in the whole system** (one id names an instance everywhere; an
    instance may move to another node and keep it);
  - video outputs: the **node declares its capacity** (physical HDMI
    outputs), **each instance the number it uses**; the Core refuses when
    the sum exceeds the node's, as for decoders (shared by the node's
    instances). The connector of each output stays a local setting;
  - access token: **later**, one per node, stored hashed in the Core, sent by
    the agent in a header (authentication is out of scope today);
  - configuration version **per instance and per node**: the agent reapplies
    only the instances whose version changed; `config_changed` lists them;
  - CI: the generic agent is tested on Linux and **Windows** (`agent-windows`).
