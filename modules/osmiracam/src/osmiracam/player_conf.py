"""Generate osmiracam-player.conf from the instance configuration.

The player has a set number of inputs (slots in agent.toml, "cameras" in
osmiracam-player.conf). Each source keeps its input
while it stays in the configuration (assign_slots): adding, removing or
changing a source only touches its own input. A free input has no URL, so
the player does not try to connect it (disabled, NO SIGNAL if shown).
"""

from collections.abc import Mapping

from osmiracam.config import InstanceConfig, Source
from osmiracam.settings import MAX_OUTPUTS, PlayerSettings

UNUSED_SLOT_URL = ""  # no URL: the player disables the input
DEFAULT_LATENCY_MS = 20
TALLY_VALUES = ("off", "pvw", "pgm")

Assignment = list[str | None]  # source id per input (index 0 = cam1), None = free
Selections = dict[int, str | None]  # source chosen by the Core per output (1 = first)


def assign_slots(
    config: InstanceConfig, slots: int, previous: Assignment | None = None
) -> Assignment:
    """Sources keep their input; removed sources free theirs; new sources take
    the first free inputs, in position order. Sources beyond the inputs are left out."""
    wanted = [c.id for c in config.sources]
    kept: Assignment = [cid if cid in wanted else None for cid in (previous or [])[:slots]]
    kept += [None] * (slots - len(kept))
    for cid in wanted:
        if cid in kept:
            continue
        if None not in kept:
            break
        kept[kept.index(None)] = cid
    return kept


def slot_sources(
    config: InstanceConfig, slots: int, assignment: Assignment | None = None
) -> list[Source | None]:
    """Source in each player input (index 0 = cam1), None for a free input."""
    assignment = assignment or assign_slots(config, slots)
    by_id = {c.id: c for c in config.sources}
    return [by_id.get(cid) if cid else None for cid in assignment]


def display_slot(
    config: InstanceConfig, slots: int, source_id: str | None, assignment: Assignment | None = None
) -> int:
    """The player input to show for the source chosen by the Core.

    Falls back to the first source the operator may view (ADR 0009: no choice
    from the Core, or a source that is not, or no longer, viewable here).
    """
    sources = slot_sources(config, slots, assignment)
    for index, source in enumerate(sources, start=1):
        if source is not None and source.view and source.id == source_id:
            return index
    for index, source in enumerate(sources, start=1):
        if source is not None and source.view:
            return index
    return 1


def slot_inputs(
    config: InstanceConfig,
    slots: int,
    assignment: Assignment | None = None,
    tag_instance: bool = True,
    umd: Mapping[str, str] | None = None,
) -> list[tuple[str, str, int]]:
    """(url, label, SRT latency in ms) of each input, as the player must have them.
    Each input has its own latency: changing it only reconnects that input.
    umd: text from the Core per source id (missing: the source's label)."""
    inputs = []
    for source in slot_sources(config, slots, assignment):
        if source is None:
            inputs.append((UNUSED_SLOT_URL, "", DEFAULT_LATENCY_MS))
        else:
            url = (
                tag_streamid(source.srt_url, config.instance_id) if tag_instance else source.srt_url
            )
            label = umd_text(source, umd)
            inputs.append((_one_line(url), label, source.latency_ms))
    return inputs


def umd_text(source: Source, umd: Mapping[str, str] | None = None) -> str:
    """Text shown on a source's UMD: the Core's text, else the source's label."""
    return _one_line((umd or {}).get(source.id) or source.label)


def tally_of(source_id: str, tally: Mapping[str, str] | None = None) -> str:
    value = (tally or {}).get(source_id, "off")
    return value if value in TALLY_VALUES else "off"


def output_count(config: InstanceConfig) -> int:
    """Video outputs of the instance (from the Core), within what the player supports."""
    return max(1, min(config.outputs, MAX_OUTPUTS))


def general(
    config: InstanceConfig, settings: PlayerSettings, assignment: Assignment | None = None
) -> list[str]:
    """[general] settings that need a restart of the player when they change
    (start_camera excepted: it only matters at start). The SRT latency is per
    input ([camN] latency_ms): the general value is only a fixed default."""
    lines = [
        f"cameras = {settings.slots}",
        f"outputs = {output_count(config)}",
        f"srt_latency_ms = {DEFAULT_LATENCY_MS}",
        f"http_port = {settings.http_port}",
    ]
    lines += [f"{key} = {_one_line(value)}" for key, value in sorted(settings.general.items())]
    return lines


def output_settings(settings: PlayerSettings, output: int) -> list[str]:
    """[outputN] keys from agent.toml (connector...), start_camera excepted."""
    keys = settings.outputs.get(output, {})
    return [f"{key} = {_one_line(value)}" for key, value in sorted(keys.items())]


def restart_settings(
    config: InstanceConfig, settings: PlayerSettings, assignment: Assignment | None = None
) -> list[str]:
    """Everything in osmiracam-player.conf that only applies when the player starts again."""
    lines = general(config, settings, assignment)
    for output in range(2, output_count(config) + 1):
        lines += [f"[output{output}]", *output_settings(settings, output)]
    return lines


def tag_streamid(url: str, instance_id: str) -> str:
    """Add instance=<id> to the MediaMTX streamid of an SRT URL.

    MediaMTX shows it as the "query" of the connection, so OsmiraCore can tell
    which instance reads a stream even behind NAT (ADR 0010). Format:
    read:<path>[:<user>:<pass>][:<query>]. Other URLs are left untouched.
    """
    base, sep, query = url.partition("?")
    if not sep:
        return url
    parts = query.split("&")
    for index, part in enumerate(parts):
        if not part.startswith("streamid=read:"):
            continue
        value = part.removeprefix("streamid=")
        fields = value.split(":")
        tag = f"instance={instance_id}"
        if len(fields) == 2:  # read:cam1
            value += f":::{tag}"
        elif len(fields) == 4:  # read:cam1:user:pass
            value += f":{tag}"
        elif len(fields) >= 5 and "instance=" not in fields[4]:  # existing query
            value += f"&{tag}"
        parts[index] = f"streamid={value}"
    return f"{base}?{'&'.join(parts)}"


def render(
    config: InstanceConfig,
    settings: PlayerSettings,
    selections: Selections | None = None,
    tag_instance: bool = True,
    assignment: Assignment | None = None,
    umd: Mapping[str, str] | None = None,
    tally: Mapping[str, str] | None = None,
) -> str:
    """osmiracam-player.conf text; each output starts on its selected source if possible.

    tag_instance: sign the SRT connections with the instance id (tag_streamid).
    umd, tally: per source id, from the Core (missing: label, off), so that a
    restarted the player shows them at once.
    """
    lines = [
        "# Generated by the OsmiraCam instance from the OsmiraCore configuration.",
        f"# Config version: {config.version}",
        "# Do not edit: overwritten at every configuration change.",
        "",
        "[general]",
        *general(config, settings, assignment),
    ]
    selections = selections or {}

    def start(output: int) -> str:
        slot = display_slot(config, settings.slots, selections.get(output), assignment)
        return f"start_camera = {slot}"

    lines.append(start(1))
    for output in range(2, output_count(config) + 1):
        lines += ["", f"[output{output}]", *output_settings(settings, output), start(output)]
    inputs = slot_inputs(config, settings.slots, assignment, tag_instance, umd)
    sources = slot_sources(config, settings.slots, assignment)
    for index, ((url, label, latency), source) in enumerate(
        zip(inputs, sources, strict=True), start=1
    ):
        state = tally_of(source.id, tally) if source is not None else "off"
        lines += ["", f"[cam{index}]", f"url = {url}", f"latency_ms = {latency}"]
        lines += [f"label = {label}", f"tally = {state}"]
    return "\n".join(lines) + "\n"


def _one_line(value: str) -> str:
    # osmiracam-player.conf is line based: a newline in a label would break the file.
    return " ".join(value.splitlines()).strip()
