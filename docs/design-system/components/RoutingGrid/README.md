# RoutingGrid

Which source each instance output shows (the matrix, ADR 0009): sources in rows, instance outputs in columns. The Core commands, the instance executes.

- Cell borders are 2px `border-strong`: the grid must read at a glance.
- `os-routing` table inside an `os-table__scroll` box; the source column stays on the left while the grid scrolls.
- **Column head** (`os-routing__head`): status dot and instance label (`os-routing__id`, the ID in `title`), then `os-routing__meta` lines: "Out N", the screen ("HDMI-A-1 1920x1080@50"). Problems in `os-routing__meta--warning`: "No screen", "Showing cam2" when the output shows something else than the choice. No tally in the column head: it would sit next to the green online dot.
- **Row head**: source label (`os-routing__name`, the ID in `title`) followed by its tally dot (TallyBadge, compact form): red on program, green on preview, nothing otherwise.
- **Cells** (`os-route`): one color per state, no text; the state is in `title` and `aria-label`.
  - `os-route--shown`: on the output now. Solid `accent`: it is the selection, never red or green, so it is never read as tally.
  - `os-route--pending`: asked, not shown yet. Solid `warning`.
  - `os-route--ready`: decoded with signal, the switch is immediate. `success-bg`.
  - `os-route--no_signal`: decoded, no signal now. `surface-3` with a dashed `success` ring.
  - `os-route--idle`: allowed, not decoded (switching waits for a key frame). Empty.
  - `os-route--forbidden`: no view right. Hatched, not a button.
- A legend (`os-routing__legend`) lists every state under the grid.
- **Switching is immediate**: a press on a cell routes the source (on `pointerdown`, so a grid refresh between press and release cannot lose it). This is deliberate: OsmiraCam outputs are camera operators' monitors, not the program, so principle 4 (confirm what goes to air) does not apply. An output that really feeds the air will need a confirmation or a hold.
- The grid refreshes in place (no reordering): rows by source, columns by instance then output.
