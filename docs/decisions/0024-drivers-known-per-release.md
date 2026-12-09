# 0024 — Drivers known per release, declarative drivers removed

- Status: Accepted
- Date: 2026-12-09
- Supersedes: ADR 0018; amends ADR 0015 (driver list)

## Context
ADR 0018 added declarative camera drivers, written in the Core as JSON, so
that a brand could be added without a new agent. In practice no real camera
could use them:
- Panasonic AW: the only declarative driver (`panasonic_aw_http`) sends
  exactly what the built-in `panasonic_aw` already sends;
- Sony FR7: needs a Referer header, a pan/tilt speed range read at start and
  a focus speed emulated with position steps (built-in `sony_cgi`);
- Canon CR-N: wants a direction word and a separate speed, which the format
  cannot produce (built-in `canon_wvhttp`);
- VISCA over IP: binary over UDP, a new engine anyway.

Real cameras always have a detail (authentication, state, focus ramp, stop
safety) that a description cannot express without growing into a language,
which ADR 0018 refused for security. Meanwhile the format cost a copy of code
between Core and agent, a JSON editor, a definition in every node
configuration and an HTTP engine in the agent.

ADR 0015 also made the Core learn the drivers only from the catalogs the
nodes report: with no agent connected, the driver menu was empty.

## Decision
- **Same version everywhere**: the Core and the modules of a deployment run
  the same release. A release has **one list of drivers**.
- That list is described once, in a small shared package **`osmira-drivers`**
  (folder `drivers/`): name, label, capabilities and options of each camera
  driver. Descriptions only, no hardware code, no dependency.
- The **Core** depends on it: it offers the drivers of the release and checks
  their options even when no agent is connected; a driver that is not in the
  release is refused.
- **OsmiraCam** depends on it: each driver class keeps its code and its
  `name`, and takes its label, capabilities and options from the package. A
  test checks that each description has its code and the other way round;
  a class whose name is not described cannot be loaded.
- **Declarative drivers are removed**: format, engine, Core editor, table,
  `definition` in the node configuration, `osmiracam-ptz --definition`.
  `GET /api/drivers` stays, read only: the drivers of the release, the nodes
  that reported each one and the sources that use it.
- The nodes still report their catalog: the Core flags a source whose driver
  is missing on the node of an instance allowed to drive it (a node of
  another version).
- Adding a brand = a new release: describe the driver in `osmira-drivers`,
  write its code in the module, deploy everything.

## Rejected options
- **The Core imports the OsmiraCam module**: it would pull `evdev` (compiled,
  Linux only) and all the module's code into the Core; the Core would depend
  on a module.
- **A description file copied into the Core, kept equal by a test** (as the
  design system): works, but a copy to keep up at every new driver.
- **Keep learning the list from the nodes only**: no list without an agent.

## Consequences
- New workspace member `drivers/`; the Core (separate uv project) depends on
  it by path. A future Core package or Docker image must include it.
- Deploying means updating the Core and every node together (systemd/CD on
  the roadmap). Sources using a removed declarative driver must be moved to
  a built-in one before the update (`panasonic_aw_http` → `panasonic_aw`).

## Input drivers (2026-12-09)
- The input devices (first the DualShock 4) are described in the same
  package (`osmira_drivers.inputs`): controls with their evdev codes, how
  the device is connected, its USB ids and its **default profile**, kept in
  one place. They replace the two copies kept by hand (module
  `controllers/ds4.py` and `profiles.py`, Core `gamepads/ds4.py`).
- The reading code stays in the module (`control/inputs/`); the drawing of
  each device stays in the Core (`core/src/osmiracore/gamepads/<id>.svg`),
  as it only serves the profile editor.
- Camera drivers also say what they were **tested with** (model and
  firmware) and whether they are **test only** (`fake`: never offered in
  the interface).
