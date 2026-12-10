# GamepadMap

The drawing of an input device next to the table of its controls: the input profile editor. Click a control on the drawing to reach its row.

- `<div class="os-padmap">` with `<div class="os-padmap__drawing">` (the SVG of the input driver) and the table (`os-table os-table--middle`), one row per control.
- The drawing is the driver's own SVG: one `.ctl` group per control with `data-code` (the evdev code), plus `.pad-body`, `.pad-touch`, `.pad-note`. No color in the SVG: everything comes from here.
- States: `.assigned` (the control has a function: `accent-subtle` fill), `.selected` (the row being edited: `accent` border, 3px). The row being edited gets `os-padmap__row--selected`.
- Settings of a row sit in `os-padmap__settings`: inline labels with `os-table__input`; only the settings of the chosen function are shown (`hidden`).
- Help (what each setting does) goes behind one "?" in the column header, not in every row.
- The drawing stays in view (sticky) beside the table; one column under 960px.
- Needs the Core's `profile_editor.js` (click on the drawing, rows shown per function).
