# TextField

A labelled single-line input.

- Always a visible `<label>` above the input.
- **Never pre-fill a field with an example**, as a value or as placeholder text: it reads as data the user did not type. Leave empty fields empty.
- **Help and examples** go behind an info button (`os-info`, a "?" next to the label) that opens a small popover (`os-popover`): one or two sentences of help, then "Example:" with the value in mono. The button has an `aria-label` and toggles `aria-expanded`.
- **Errors**: add `os-field--error`; the helper line under the input says what went wrong and how to fix it.
- **Read-only values** (`os-field--readonly`, `readonly` attribute): no field box at all, the value shown as plain secondary text, a lock and "Read-only" next to the label, and a helper line saying where the value comes from. It must never look like an input you could click into.
- Focus shows an `accent` border with an `accent-subtle` ring.
- IDs and addresses may use the mono family.
- Lay several fields out in `os-fields`: a grid of 260px minimum columns with a `space-4` gap.
- `select` and `textarea` inside `os-field` look like the input (same height, surface and focus ring); the select keeps its native arrow (`color-scheme: dark`).
- A field that needs the full width of `os-fields` adds `os-field--wide`; an input with a button on the same line goes in `os-field__row`.
- The popover starts `hidden`; the Core's `ui.js` toggles it and `aria-expanded`.
- A helper line that warns without blocking (a server unreachable, type the value by hand) adds `os-field__help--warning`.
