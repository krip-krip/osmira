# 0022 — Decoding window: many sources per operator, three decoded

- Status: Accepted
- Date: 2026-12-07
- Amends: [0002](0002-decodage-permanent-de-tous-les-flux.md) (permanent
  decoding of every allowed stream)

## Context
ADR 0002 decodes **every** source an instance may show, all the time, so any
switch is instant. A Pi 4 holds 4 decoders (CMA, HEVC block; ADR 0020 for
H.264): an operator can then only choose among 4 sources. With 10 cameras or
more on a production, this is not manageable.

The gamepad switches to the **previous** or **next** source (position order);
those are the switches that must stay clean. A jump to any other source
(Routing grid in the Core, a gamepad button "source n") can wait a little,
as long as the screen never goes black.

## Decision
- **Picture** (right `view`) means "this instance may show this source",
  with **no limit** on the number of sources. The Core sends all of them to
  the instance, in position order. Decoders no longer limit rights.
- The OsmiraCam instance decodes a **window** of sources, which are exactly
  the sources it decodes:
  - **the output the gamepad follows: 3 decoders**, for the shown source, the
    previous one and the next one (position order, wrapping around: after the
    last comes the first);
  - **the second physical output: the 4th decoder**, for its shown source
    only. It is meant for a **fixed source that rarely changes** (multiviewer,
    program): changing it simply points its input at the new source, which
    shows "NO SIGNAL" on the last picture until the new one is decoded (no
    clean switch on that output);
  - an instance with one output leaves the 4th decoder unused;
  - the same source on both outputs uses one decoder.
- **Switch inside the window** (previous / next): instant, as before (the
  picture is already decoded). The window then moves: the input of the source
  that left it is pointed at the source that entered it (`/input/N` of the
  player, the other inputs are untouched).
- **Jump outside the window** on the gamepad's output (Routing, "source n"):
  the current picture **stays on screen** until the new source is decoded,
  then the output cuts cleanly to it. While it loads, the new source takes an
  input of that output's own window (one the move will free, never the shown
  one); the window is rebuilt around the new source afterwards. The second
  output never lends or borrows an input.
- **H.264: at most one source among the 4 decoders** (ADR 0020: the
  `bcm2835-codec` block holds one 1080p50 next to HEVC, and can lock the Pi
  when overloaded). An H.264 neighbour that would be a second one is not
  preloaded. Switching to it cuts at once (user decision after the bench of
  2026-12-07): the H.264 source on screen stops being decoded and the new
  one shows NO SIGNAL until its key frame, rather than two H.264 decodes
  while it loads.
- The split (3 + 1) follows the decoders of the node: a machine with more
  decoders gets a wider window without changing the principle.
- The player (`osmiracam-player`, C) does not change: it keeps a fixed number
  of inputs (4 on a Pi 4) and decodes what they point at. The window is
  managed by the OsmiraCam instance (Python), which already reassigns inputs.

## Rejected options
- **Decode every allowed source (ADR 0002 as it was)**: 4 sources per
  operator on a Pi 4.
- **Decode only the shown source**: every switch waits for a key frame
  (rejected in ADR 0002).
- **Use the 4th decoder of a one-output instance for the source after the
  next**: the user chose to keep it unused, simple and predictable.
- **Black or NO SIGNAL during a jump on the gamepad's output**: the operator
  would lose the picture.
- **Clean switch on the second output by borrowing an input of the first
  output's window**: the operator's previous or next source would stop being
  ready for a while; the second output is meant for a fixed source instead.

## Consequences
- A source that enters the window must connect and wait for a key frame
  (MediaMTX keeps none for a new reader): about one GOP of the camera. Two very
  fast presses of "next" can reach a source not ready yet; the picture is kept
  until it is. To be measured during the bench (`docs/mesures/`).
- Core: the `decode` right no longer means "decoded all the time"; Picture
  sets `view`, and decoder counts no longer refuse a right. The H.264 limit
  becomes a rule of the window, applied by the instance. The node's
  `max_decoders` is the number of player inputs.
- The Routing grid shows the window live: its "decoded, immediate switch"
  cells are the sources of the window.
- Agent and Core protocol unchanged (configuration, `select`, status).
