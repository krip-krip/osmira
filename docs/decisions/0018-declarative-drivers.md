# 0018 — Declarative camera drivers stored in the Core

- Status: Superseded by [ADR 0024](0024-drivers-known-per-release.md) (declarative drivers removed)
- Date: 2026-11-29

## Context
Camera drivers are Python code inside the agent (ADR 0015): the Core only
knows those the stations report, so the driver menu is empty until an agent
has spoken, and adding a brand means changing and redeploying the agent. The
operator wants to add drivers himself, from the Core, and have them reach
the stations that need them.

## Decision
- A driver can be **declarative**: a JSON definition (format:
  `docs/drivers/declarative.md`) saying, per command (`pan_tilt`, `zoom`,
  `focus`, `preset_recall`, `preset_store`, `autofocus`, `stop`), which request
  to send, how to encode the values (`scale`, `offset`, `bool`) and how to
  read the answer. **Nothing in it is evaluated**: placeholders
  `{variable:encoding}` are replaced by our own parser.
- Definitions are written in the Core (page **Drivers**, `/api/drivers`) and
  stored in its database. The station config carries the definition in the
  control block of the sources that use it: the station keeps it with its
  saved configuration and drives the camera without the Core; editing a used
  driver changes the config version.
- The agent runs them with one **engine per transport**; only **HTTP** for now
  (GET/POST, Basic/Digest). It announces its engines in the catalog
  (`"engines": {"http": 1}`); the Core flags a station that cannot run them.
- Core and agent check a definition with the **same code**: the Core's
  `driver_format.py` is a copy of the agent's `definition.py`, and a test fails
  if they differ.
- **Built-in drivers stay** (`panasonic_aw`, `fake`): for protocols a
  description cannot express. A declarative name cannot take a built-in one.
- Shipped example: `panasonic_aw_http`, which sends exactly the requests of
  `panasonic_aw` (test).

## Rejected options
- **Driver code distributed by the Core**: a compromised Core (on a VPS)
  could run anything on every station; version coupling with the agent.
- **Driver list written in the Core**: rejected in ADR 0015.
- **Form-based editor first**: much longer to build; may come on top of JSON.

## Consequences
- Supersedes the part of ADR 0015 that says the Core only knows reported
  drivers; the catalog of built-in drivers keeps working as before.
- VISCA over IP (UDP, binary) and other transports need a new engine in the
  agent (and a format extension): a later decision.
- The safety rules stay in the agent (rate limit, stop first, stop on loss):
  a definition cannot weaken them.
