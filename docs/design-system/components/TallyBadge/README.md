# TallyBadge

A solid badge showing that a source is on program (ON AIR) or on preview (PREVIEW).

- Only for tally state coming from the switcher. Never for errors or success.
- Always uppercase, always solid fill. This form is what separates it from a red error badge.
- Must update instantly with the tally event; no fade or animation.
- **Compact form, a dot** (`os-dot--program`, `os-dot--preview`): where space is short, such as the rows of the RoutingGrid. Solid `tally-program` / `tally-preview`, 10px with a ring, no text; the state goes in `title`. An error is never a lone red dot: it stays a tinted badge with its icon.
