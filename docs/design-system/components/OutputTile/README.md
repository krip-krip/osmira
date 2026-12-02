# OutputTile

The state of one instance output (an HDMI port) as data, without video: the Core never receives the picture.

- **Head**: output port in `overline` style on the left; on the right the TallyBadge (ON AIR, PREVIEW) or a StatusBadge when there is a problem.
- **Source**: the routed source name in `section-title` size, the figure people read first. Under it the UMD text, or the time since the last frame when the signal is lost.
- **Stats**: three `os-stat` values from the node's reception report: format, latency, packet loss.
- Tally sets the 1px card border: `os-output--program` in `tally-program`, `os-output--preview` in `tally-preview`. No tally: default `border`.
- Lost signal (`os-output--nosignal`): a tinted `danger` "No signal" badge, the source name dimmed, stats show "None". Never a red border, which would read as ON AIR.
- No thumbnails or placeholders that imitate a picture.
- Inside a NodeGroup instance card, outputs stay compact `os-out` chips; OutputTile is the expanded view (instance details panel, Overview's on-air strip, Routing).
