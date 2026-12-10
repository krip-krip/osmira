# DataTable

Rows of homogeneous records: sources, events, drivers, users.

- Not for instances: their information differs by module. Use NodeGroup instead.
- Headers in `overline` style, uppercase, `text-muted`.
- First column: name in `body-strong` with an optional sub-label (`os-table__sub`).
- 1px `border` between rows, `surface-2` on hover. No zebra stripes.
- Rows never reorder by themselves while live data updates; sorting only happens when the user asks.
- Wrap in a horizontally scrolling box on narrow screens.
- Scroll box: `os-table__scroll`. Row actions in the last cell, `os-table__actions` (right-aligned ghost small buttons). Warnings about a row: `os-badge--warning` in `os-table__badges` under the cell value.
- The name in the first column is `os-table__name` (a link to the record when it has a page). Cells align to the top, so sub-labels and badges line up.
- A header with no visible text (the actions column) holds an `os-sr` label for screen readers.
- **Edited in place** (a list saved row by row, without a Save button): Switch cells and `os-table__input` for a short value (a position), `os-table__input os-table__input--text` for a short text (a UMD), sent on change. Add `os-table--middle` so switches and inputs line up. The row just saved gets `os-table__row--saved` (a short green wash); a refusal shows an Alert above the table and the row comes back as stored.
