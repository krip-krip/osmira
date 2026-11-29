"""Generate ptzview.conf from the station configuration.

ptzview has a set number of inputs (slots in agent.toml, "cameras" in
ptzview.conf). Each camera keeps its input
while it stays in the configuration (assign_slots): adding, removing or
changing a camera only touches its own input. A free input has no URL, so
ptzview does not try to connect it (disabled, NO SIGNAL if shown).
"""

from collections.abc import Mapping

from osmiracam_agent.settings import MAX_OUTPUTS, PtzviewSettings
from osmiracam_agent.station_config import Camera, StationConfig

UNUSED_SLOT_URL = ""  # no URL: ptzview disables the input
DEFAULT_LATENCY_MS = 20
TALLY_VALUES = ("off", "pvw", "pgm")

Assignment = list[str | None]  # camera id per input (index 0 = cam1), None = free
Selections = dict[int, str | None]  # camera chosen by the Core per output (1 = first)


def assign_slots(
    config: StationConfig, slots: int, previous: Assignment | None = None
) -> Assignment:
    """Cameras keep their input; removed cameras free theirs; new cameras take
    the first free inputs, in position order. Cameras beyond the inputs are left out."""
    wanted = [c.id for c in config.cameras]
    kept: Assignment = [cid if cid in wanted else None for cid in (previous or [])[:slots]]
    kept += [None] * (slots - len(kept))
    for cid in wanted:
        if cid in kept:
            continue
        if None not in kept:
            break
        kept[kept.index(None)] = cid
    return kept


def slot_cameras(
    config: StationConfig, slots: int, assignment: Assignment | None = None
) -> list[Camera | None]:
    """Camera in each ptzview input (index 0 = cam1), None for a free input."""
    assignment = assignment or assign_slots(config, slots)
    by_id = {c.id: c for c in config.cameras}
    return [by_id.get(cid) if cid else None for cid in assignment]


def display_slot(
    config: StationConfig, slots: int, camera_id: str | None, assignment: Assignment | None = None
) -> int:
    """ptzview input to show for the camera chosen by the Core.

    Falls back to the first camera the operator may view (ADR 0009: no choice
    from the Core, or a camera that is not, or no longer, viewable here).
    """
    cameras = slot_cameras(config, slots, assignment)
    for index, camera in enumerate(cameras, start=1):
        if camera is not None and camera.view and camera.id == camera_id:
            return index
    for index, camera in enumerate(cameras, start=1):
        if camera is not None and camera.view:
            return index
    return 1


def slot_inputs(
    config: StationConfig,
    slots: int,
    assignment: Assignment | None = None,
    tag_station: bool = True,
    umd: Mapping[str, str] | None = None,
) -> list[tuple[str, str, int]]:
    """(url, label, SRT latency in ms) of each input, as ptzview must have them.
    Each input has its own latency: changing it only reconnects that input.
    umd: text from the Core per camera id (missing: the camera's label)."""
    inputs = []
    for camera in slot_cameras(config, slots, assignment):
        if camera is None:
            inputs.append((UNUSED_SLOT_URL, "", DEFAULT_LATENCY_MS))
        else:
            url = tag_streamid(camera.srt_url, config.station_id) if tag_station else camera.srt_url
            label = umd_text(camera, umd)
            inputs.append((_one_line(url), label, camera.latency_ms))
    return inputs


def umd_text(camera: Camera, umd: Mapping[str, str] | None = None) -> str:
    """Text shown on a camera's UMD: the Core's text, else the camera's label."""
    return _one_line((umd or {}).get(camera.id) or camera.label)


def tally_of(camera_id: str, tally: Mapping[str, str] | None = None) -> str:
    value = (tally or {}).get(camera_id, "off")
    return value if value in TALLY_VALUES else "off"


def output_count(config: StationConfig) -> int:
    """Video outputs of the station (from the Core), within what ptzview supports."""
    return max(1, min(config.outputs, MAX_OUTPUTS))


def general(
    config: StationConfig, settings: PtzviewSettings, assignment: Assignment | None = None
) -> list[str]:
    """[general] settings that need a restart of ptzview when they change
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


def output_settings(settings: PtzviewSettings, output: int) -> list[str]:
    """[outputN] keys from agent.toml (connector...), start_camera excepted."""
    keys = settings.outputs.get(output, {})
    return [f"{key} = {_one_line(value)}" for key, value in sorted(keys.items())]


def restart_settings(
    config: StationConfig, settings: PtzviewSettings, assignment: Assignment | None = None
) -> list[str]:
    """Everything in ptzview.conf that only applies when ptzview starts again."""
    lines = general(config, settings, assignment)
    for output in range(2, output_count(config) + 1):
        lines += [f"[output{output}]", *output_settings(settings, output)]
    return lines


def tag_streamid(url: str, station_id: str) -> str:
    """Add station=<id> to the MediaMTX streamid of an SRT URL.

    MediaMTX shows it as the "query" of the connection, so OsmiraCore can tell
    which station reads a stream even behind NAT (ADR 0010). Format:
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
        tag = f"station={station_id}"
        if len(fields) == 2:  # read:cam1
            value += f":::{tag}"
        elif len(fields) == 4:  # read:cam1:user:pass
            value += f":{tag}"
        elif len(fields) >= 5 and "station=" not in fields[4]:  # existing query
            value += f"&{tag}"
        parts[index] = f"streamid={value}"
    return f"{base}?{'&'.join(parts)}"


def render(
    config: StationConfig,
    settings: PtzviewSettings,
    selections: Selections | None = None,
    tag_station: bool = True,
    assignment: Assignment | None = None,
    umd: Mapping[str, str] | None = None,
    tally: Mapping[str, str] | None = None,
) -> str:
    """ptzview.conf text; each output starts on its selected camera if possible.

    tag_station: sign the SRT connections with the station id (tag_streamid).
    umd, tally: per camera id, from the Core (missing: label, off), so that a
    restarted ptzview shows them at once.
    """
    lines = [
        "# Generated by osmiracam-agent from the OsmiraCore configuration.",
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
    inputs = slot_inputs(config, settings.slots, assignment, tag_station, umd)
    cameras = slot_cameras(config, settings.slots, assignment)
    for index, ((url, label, latency), camera) in enumerate(
        zip(inputs, cameras, strict=True), start=1
    ):
        state = tally_of(camera.id, tally) if camera is not None else "off"
        lines += ["", f"[cam{index}]", f"url = {url}", f"latency_ms = {latency}"]
        lines += [f"label = {label}", f"tally = {state}"]
    return "\n".join(lines) + "\n"


def _one_line(value: str) -> str:
    # ptzview.conf is line based: a newline in a label would break the file.
    return " ".join(value.splitlines()).strip()
