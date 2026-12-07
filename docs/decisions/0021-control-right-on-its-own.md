# 0021 — The control right stands on its own

- Status: Accepted
- Date: 2026-12-07

## Context
Rights were nested: `control` ⇒ `view` ⇒ `decode`. The sources an operator
sees change fast (Routing, gamepad), and the user wants to give the control
right ahead, separately, to every camera an operator may come to see, without
giving the picture yet. On the other hand, an operator must **never** drive a
camera that is not on their screen.

## Decision
- `control` no longer requires `view`. `view` still requires `decode`
  (ADR 0002: only a decoded stream can be shown).
- At run time nothing changes: the gamepad drives the source shown on the
  output it follows, and only if it has `control`. The node configuration
  only carries decoded sources, so a `control` right alone is stored but has
  no effect until the source gets its picture.
- Web interface: the sources of an instance are on its own page (Nodes /
  Instances), one row per source with a **Position** (any number, just an
  order), a **Picture** switch (`decode` + `view` together) and a **Control**
  switch, each change saved at once. The REST API keeps `decode`, `view`,
  `control`.

## Consequences
- No change in the agent or the OsmiraCam module.
- A right with nothing on is kept with its position (switching off is not
  removing).
- A row with `decode` but not `view` (possible through the API) shows Picture
  off; switching it on or off in the page sets both.
