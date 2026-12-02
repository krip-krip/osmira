# MetricCard

A tile showing one live resource value of a node: CPU, temperature, CMA memory, decoders.

- Label left, context right (capacity or threshold) in the head; value in `metric` style; optional bar.
- Bar is `accent` by default, `warning` above a threshold. Do not use red unless the value is an error.
- Values update in place with tabular figures; no animation of the number.
- Lay tiles out in a grid with a `space-3` gap.
