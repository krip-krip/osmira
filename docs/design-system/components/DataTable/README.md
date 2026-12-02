# DataTable

Rows of homogeneous records: sources, events, drivers, users.

- Not for instances: their information differs by module. Use NodeGroup instead.
- Headers in `overline` style, uppercase, `text-muted`.
- First column: name in `body-strong` with an optional sub-label (`os-table__sub`).
- 1px `border` between rows, `surface-2` on hover. No zebra stripes.
- Rows never reorder by themselves while live data updates; sorting only happens when the user asks.
- Wrap in a horizontally scrolling box on narrow screens.
