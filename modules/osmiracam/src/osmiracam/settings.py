"""Local settings of OsmiraCam on a node: the [osmiracam] table of agent.toml
(see agent/agent.toml.example)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# MAX_CAMS and MAX_OUTPUTS in modules/osmiracam/player/src/player.h.
MAX_SLOTS = 16
MAX_OUTPUTS = 4
# Relative to the folder of agent.toml (agent/).
DEFAULT_BINARY = "../modules/osmiracam/player/osmiracam-player"


@dataclass(frozen=True)
class PlayerSettings:
    binary: Path
    conf_path: Path
    http_port: int = 8081
    # Inputs of the player ("cameras" in osmiracam-player.conf), 1 to MAX_SLOTS.
    # The real limit is the hardware: on a Pi 4, 4 1080p50 streams, at most
    # one of them H.264 (ADR 0020).
    slots: int = 4
    # Decoding window of the output the gamepad follows (ADR 0022): its shown
    # source and its neighbours; every other output decodes its shown source.
    window: int = 3
    # A jump outside the window keeps the picture until the new source is
    # decoded, at most this long: then the output switches anyway (NO SIGNAL).
    jump_timeout_s: float = 5.0
    stop_timeout_s: float = 5.0
    restart_delay_s: float = 2.0
    # How long to keep retrying a switch while the player is (re)starting.
    select_retry_s: float = 10.0
    # Extra keys copied as-is into the [general] section of osmiracam-player.conf.
    general: dict[str, str] = field(default_factory=dict)
    # Extra keys of outputs 2.. ([osmiracam.player.output2]...), copied into
    # [outputN]. Output 1 is set by `general` (connector, hdmi_mode...).
    outputs: dict[int, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class ControlSettings:
    """[osmiracam.control]: camera control with a gamepad (ADR 0015, 0016)."""

    enabled: bool = True
    # A long press on a preset button stores the preset (overwrites the
    # camera's). Set to false for tests on cameras whose presets must stay.
    allow_preset_store: bool = True


@dataclass(frozen=True)
class OsmiraCamSettings:
    player: PlayerSettings
    # Where the instance keeps its files (selection, slots, player conf).
    state_dir: Path
    # Sign SRT connections with instance=<id> in the MediaMTX streamid (ADR 0010).
    tag_srt_streamid: bool = True
    control: ControlSettings = field(default_factory=ControlSettings)


def load(data: dict[str, Any], settings_dir: Path, state_dir: Path) -> OsmiraCamSettings:
    """Read the [osmiracam] table. Relative paths start at the folder of
    agent.toml; the player conf goes to the instance's folder by default."""

    def resolve(value: str) -> Path:
        p = Path(value).expanduser()
        return p if p.is_absolute() else (settings_dir / p).resolve()

    pv = data.get("player", {})
    slots = int(pv.get("slots", 4))
    if not 1 <= slots <= MAX_SLOTS:
        raise ValueError(f"[osmiracam.player] slots = {slots}, expected 1 to {MAX_SLOTS}")
    window = int(pv.get("window", 3))
    if not 1 <= window <= slots:
        raise ValueError(f"[osmiracam.player] window = {window}, expected 1 to slots ({slots})")
    player = PlayerSettings(
        binary=resolve(pv.get("binary", DEFAULT_BINARY)),
        conf_path=(
            resolve(pv["conf_path"]) if "conf_path" in pv else state_dir / "osmiracam-player.conf"
        ),
        http_port=int(pv.get("http_port", 8081)),
        slots=slots,
        window=window,
        jump_timeout_s=float(pv.get("jump_timeout_s", 5.0)),
        stop_timeout_s=float(pv.get("stop_timeout_s", 5.0)),
        restart_delay_s=float(pv.get("restart_delay_s", 2.0)),
        select_retry_s=float(pv.get("select_retry_s", 10.0)),
        general={k: str(v) for k, v in pv.get("general", {}).items()},
        outputs={
            n: {k: str(v) for k, v in pv.get(f"output{n}", {}).items()}
            for n in range(2, MAX_OUTPUTS + 1)
            if f"output{n}" in pv
        },
    )
    control = data.get("control", {})
    return OsmiraCamSettings(
        player=player,
        state_dir=state_dir,
        tag_srt_streamid=bool(data.get("tag_srt_streamid", True)),
        control=ControlSettings(
            enabled=bool(control.get("enabled", True)),
            allow_preset_store=bool(control.get("allow_preset_store", True)),
        ),
    )
