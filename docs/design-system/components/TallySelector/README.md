# TallySelector

Three buttons, OFF / PVW / PGM, to set the tally of a source by hand (Tally and UMD page). The tally normally comes from a switcher; this is for tests and as a fallback.

- `<div class="os-tallysel" role="group" aria-label="Tally of CAM 1">` with three `<button>`: `os-tallysel__off`, `os-tallysel__pvw`, `os-tallysel__pgm`. The active one has `aria-pressed="true"`, the others `"false"`.
- Active PGM and PVW are solid `tally-program` / `tally-preview`, the same form as a TallyBadge: never confused with a tinted error badge. Active OFF is `surface-3`. Inactive buttons stay grey.
- Labels uppercase: OFF, PVW, PGM.
- Applied at once, without confirmation: it changes the tally shown to the operators, not the video on air.
