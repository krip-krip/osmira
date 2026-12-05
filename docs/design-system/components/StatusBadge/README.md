# StatusBadge

A tinted label for the state of a node, instance, source or adapter.

- Variants: `success` (Online, Running, Installed), `warning` (degraded, not started, threshold), `danger` (errors), `info` (neutral news), `neutral` (offline, absent, idle).
- Sentence case, one or two words.
- Errors should carry an icon (`os-badge__icon`, an inline SVG drawn in `currentColor`) so they are never confused with a solid ON AIR tally badge.
- For on-air state use TallyBadge, never StatusBadge.
