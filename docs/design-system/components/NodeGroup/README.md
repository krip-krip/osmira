# NodeGroup

One block per node with the instances it hosts inside it, so the Nodes page and the Instances page become a single page.

Structure: a node hosts, an instance does. The nesting is the message: every instance card sits inside the node that runs it.

## Node header (`os-node__head`)

- Status dot, node name, platform.
- 2 to 4 compact stats (`os-stat`): the node resources that matter for its instances (CPU, temperature, decoders, network). Segmented bars only for bounded resources; decoders use one segment per decoder.
- A stat past its threshold uses `os-stat__value--warning` (amber, never red).
- Heartbeat or last seen. Actions on the right as ghost buttons.
- An offline node collapses to its header only (`os-node--offline`), with an Offline badge and its configured instance count.

## Instance card (`os-instance`)

Every card has the same skeleton, so the page stays calm whatever the module:

1. **Head**: instance ID (`body-strong`), module in mono underneath, state badge on the right.
2. **Facts**: exactly three `os-stat` key/value pairs, chosen by the module's adapter. Examples: osmiracam decoding, latency, controller; encoder format, bitrate, dropped frames; mediamtx streams in, readers, worst RTT.
3. **Outputs** (optional): one `os-out` chip per output or destination. On-air outputs carry a TallyBadge inside the chip.

The whole card may be a link (`<a class="os-instance">`) to the instance's details; the border lightens on hover.

A card that cannot run shows a one-line reason (`os-instance__note`) instead of facts. Details beyond the three facts open in a side panel, never inline.

The last tile of each node is "Add instance" (`os-instance--add`).

## Rules

- Instances joined directly by the Core (no node) go in a last group titled "Direct instances", with the same cards.
- Grid of cards inside a node: `auto-fill`, 260px minimum, `space-3` gap. Nodes stack `space-3` apart.
- Order is stable: nodes by name, instances by ID. Live updates never reorder or resize cards.
- Do not use DataTable for instances: their facts differ by module.
- An output with a problem (no screen) shows its reason in `os-out__problem` inside the chip.
