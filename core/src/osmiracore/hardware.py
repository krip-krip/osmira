"""Capacities of a node per hardware model (ADR 0023): prefilled when its agent
announces itself, editable afterwards. The model is what the agent reports
(/proc/device-tree/model on a Raspberry Pi)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Capacities:
    # Streams decoded at once, all instances together (ADR 0002, 0022).
    max_decoders: int
    # Among them, H.264 sources (ADR 0020).
    max_h264_decoders: int
    # Physical video outputs (HDMI).
    outputs: int


# Model name prefix -> capacities measured on the bench (docs/mesures/).
KNOWN: dict[str, Capacities] = {
    # 4 HEVC 1080p50, at most one of them H.264 (CMA, ADR 0020); 2 micro-HDMI.
    "Raspberry Pi 4 Model B": Capacities(max_decoders=4, max_h264_decoders=1, outputs=2),
}
# Unknown model: nothing assumed, the user types the figures in the Core.
UNKNOWN = Capacities(max_decoders=0, max_h264_decoders=0, outputs=0)


def capacities(model: str | None) -> Capacities:
    for prefix, known in KNOWN.items():
        if model and model.startswith(prefix):
            return known
    return UNKNOWN
