# Panel

The main container for a group of related content on a page.

- `os-panel` on `surface-1` with a 1px `border` and `radius-lg`; no shadow.
- Optional header (`os-panel__header`) with a title and a short meta on the right (count, scope).
- Body content provided by the consumer; tables go directly under the header without body padding.
- Panels sit `space-5` apart. Do not nest panels.
- Stack panels in `os-stack` (a column, `space-5` gap).
