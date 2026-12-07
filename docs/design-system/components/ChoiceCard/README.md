# ChoiceCard

Two to four exclusive choices that each need a sentence of explanation ("Via a media server" / "Direct from the sender").

- `os-choices` (grid, 260px minimum columns) holding one `<label class="os-choice">` per choice: a radio input, then `os-choice__title` and `os-choice__desc`.
- The chosen card gets an `accent` border on `accent-subtle`; the others stay on `surface-2`.
- Use a Select instead when the choices need no explanation or are more than four.

Preview: `../Form/preview.html`.
