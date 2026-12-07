# Form

A page that creates or edits one thing (a source, a node, an instance).

- Page header: "Add source" when creating, the thing's name when editing; a ghost back link above the title.
- Errors first: one Alert (`os-alert--danger`) above the sections.
- Sections are Panels (`os-panel`, title in the header) stacked in `os-stack`; their fields sit in `os-fields`. A field that needs the full width adds `os-field--wide`. A field with a button on the same line (input + "Detect") wraps both in `os-field__row`.
- No placeholders and no pre-filled examples (see TextField). What an empty field means goes on its help line ("Empty: auto, taken from the stream"); examples go behind the "?".
- `os-form__actions` after the sections: the primary button ("Create", "Save") then a secondary "Cancel" link.
- Deleting is a separate panel at the very bottom with an `os-btn--danger` behind a confirmation, never next to the primary button.
- The "?" buttons need the Core's `ui.js` (opens and closes `os-popover`, Escape or a click elsewhere closes it).
