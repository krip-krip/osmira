"""API request and response bodies (Pydantic). See docs/api.md."""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Text identifiers chosen by the user: cam1, panelTest...
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")]


class StrictModel(BaseModel):
    # Reject unknown fields: a typo in a curl command must not be silently ignored.
    model_config = ConfigDict(extra="forbid")


SrtUrl = Annotated[str, Field(pattern=r"^srt://", max_length=500)]


class Media(StrictModel):
    """How the stations receive the picture.

    via "media_server": a path of a media server (the station calls it).
    via "direct": straight from the source, the station as SRT caller (it
    calls host:port) or listener (it waits for the source on port).
    srt_url: send it only to impose a URL instead of the computed one; null or
    the computed URL itself means "use the computed URL".
    """

    # Type of stream: only SRT for now, others may come (ADR 0017).
    type: Literal["srt"] = "srt"
    via: Literal["media_server", "direct"] = "direct"
    media_server_id: Identifier | None = None
    path: Annotated[str, Field(pattern=r"^[^\s:?&]{1,200}$")] | None = None
    mode: Literal["caller", "listener"] = "caller"
    host: Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-\[\]:]{1,253}$")] | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    srt_url: SrtUrl | None = None
    latency_ms: Annotated[int, Field(ge=0, le=10_000)] = 20
    # Expected format. None = auto: nothing declared, the stations play what
    # they receive and the Core shows what was actually received.
    codec: Literal["hevc", "h264"] | None = None
    width: Annotated[int, Field(gt=0, le=7680)] | None = None
    height: Annotated[int, Field(gt=0, le=4320)] | None = None
    fps: Annotated[int, Field(gt=0, le=120)] | None = None

    @model_validator(mode="after")
    def check_via(self) -> Self:
        if self.via == "media_server":
            if not self.media_server_id:
                raise ValueError("a media server is required for via 'media_server'")
            if not self.path and not self.srt_url:
                raise ValueError("a path (or an SRT URL) is required for via 'media_server'")
        elif not self.srt_url:
            if not self.port:
                raise ValueError("a port (or an SRT URL) is required for via 'direct'")
            if self.mode == "caller" and not self.host:
                raise ValueError("a host (or an SRT URL) is required in caller mode")
        return self


class MediaOut(Media):
    # Effective URL sent to the stations (override or computed).
    srt_url: str
    # URL computed from "via" (None if it cannot be computed).
    srt_url_computed: str | None
    srt_url_overridden: bool

    @model_validator(mode="after")
    def check_via(self) -> Self:  # stored data is already valid
        return self


class ConfigMedia(StrictModel):
    """What a station needs to receive the stream."""

    type: str
    srt_url: str
    latency_ms: int
    codec: str | None
    width: int | None
    height: int | None
    fps: int | None


class ReceivedMedia(StrictModel):
    """Format actually received by a station (from its status report)."""

    station_id: str
    width: int | None
    height: int | None
    fps: float | None
    # Seconds since that station reported it.
    seconds_since: float


class ServerStream(StrictModel):
    """The source's stream as the media server sees it."""

    server_id: str
    path: str
    ready: bool
    codec: str | None  # hevc, h264...
    width: int | None
    height: int | None


class ControlBase(StrictModel):
    # Name of the agent-side driver; "none": not a camera, the source cannot be driven.
    driver: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,32}$")] = "none"
    host: Annotated[str, Field(max_length=253)] | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    username: Annotated[str, Field(max_length=100)] | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class ControlIn(ControlBase):
    # Write-only. On update: absent or null keeps the stored password, "" clears it.
    password: Annotated[str, Field(max_length=200)] | None = None


class ControlOut(ControlBase):
    password_set: bool


class SourceUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    media: Media
    control: ControlIn = Field(default_factory=ControlIn)


class SourceCreate(SourceUpdate):
    id: Identifier


class SourceOut(StrictModel):
    id: str
    label: str
    media: MediaOut
    control: ControlOut
    # What online stations actually receive (None: no station streams it now).
    received: ReceivedMedia | None = None
    # The stream as the media server sees it (None: no media server knows it).
    server_stream: ServerStream | None = None
    # Declared values that differ from what is received.
    warnings: list[str] = Field(default_factory=list)


class StationUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    # Hardware capacity of this station, no global limit (4 for a Pi 4 in 1080p50).
    max_decoders: Annotated[int, Field(ge=0)] = 4
    # Number of video outputs (destinations in the matrix).
    outputs: Annotated[int, Field(ge=1)] = 1


class StationCreate(StationUpdate):
    id: Identifier


class StationOut(StationUpdate):
    id: str


class RightIn(StrictModel):
    position: Annotated[int, Field(ge=1)]
    decode: bool = False
    view: bool = False
    control: bool = False

    @model_validator(mode="after")
    def check_levels(self) -> Self:
        # control implies view, view implies decode (ADR 0002: only a decoded
        # stream can be shown).
        if self.view and not self.decode:
            raise ValueError("'view' requires 'decode'")
        if self.control and not self.view:
            raise ValueError("'control' requires 'view'")
        return self


class RightOut(RightIn):
    source_id: str


# --- input profiles (ADR 0016; format of osmiracam_agent/control/mapping.py) ------

AxisAction = Literal["pan", "tilt", "zoom", "focus"]
UsbId = Annotated[str, Field(pattern=r"^[0-9a-f]{4}:[0-9a-f]{4}$")]
ControlCode = Annotated[str, Field(pattern=r"^(ABS|BTN|KEY)_[A-Z0-9_]{1,24}$")]
StrictBool = Annotated[bool, Field(strict=True)]  # "yes" is not true


class ProfileMatch(StrictModel):
    input: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,32}$")] = "evdev"
    usb_ids: list[UsbId] = Field(default_factory=list)  # empty: any device of that input


class AxisMapping(StrictModel):
    # select_source (D-pad): negative side = previous source, positive = next;
    # only "invert" applies then.
    action: AxisAction | Literal["select_source"]
    deadzone: Annotated[float, Field(ge=0, le=0.9)] = 0.1
    curve: Annotated[float, Field(ge=0.2, le=5)] = 1.0
    invert: StrictBool = False
    # Sensitivity: the speed reached with the control at the end of its travel.
    max_speed: Annotated[float, Field(ge=0, le=1)] = 1.0
    range: Literal["stick", "trigger"] = "stick"
    direction: Literal[1, -1] = 1  # trigger only


class SpeedButton(StrictModel):
    action: Literal["speed"]
    axis: AxisAction
    value: Annotated[float, Field(ge=-1, le=1)]


class PresetButton(StrictModel):
    action: Literal["preset"]
    number: Annotated[int, Field(ge=1, le=100)]


class SelectSourceButton(StrictModel):
    action: Literal["select_source"]
    target: Literal["previous", "next"] | Annotated[int, Field(ge=1)]


class StopButton(StrictModel):
    action: Literal["stop"]


class AutofocusButton(StrictModel):
    action: Literal["autofocus"]
    on: StrictBool


ButtonMapping = Annotated[
    SpeedButton | PresetButton | SelectSourceButton | StopButton | AutofocusButton,
    Field(discriminator="action"),
]


class RumbleSettings(StrictModel):
    """When the gamepad vibrates, each chosen separately (all off by default)."""

    camera_error: StrictBool = False
    preset_store: StrictBool = False
    preset_recall: StrictBool = False


class ProfileData(StrictModel):
    """What the stations receive: the mapping of one gamepad model."""

    match: ProfileMatch = Field(default_factory=ProfileMatch)
    long_press_s: Annotated[float, Field(ge=0.2, le=10)] = 1.5
    rumble: RumbleSettings = Field(default_factory=RumbleSettings)
    axes: dict[ControlCode, AxisMapping] = Field(default_factory=dict)
    buttons: dict[ControlCode, ButtonMapping] = Field(default_factory=dict)


class InputProfileUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    gamepad: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,32}$")] = "ds4"
    data: ProfileData

    @model_validator(mode="after")
    def check_controls(self) -> Self:
        from osmiracore.gamepads import get_model

        model = get_model(self.gamepad)
        if model is None:
            raise ValueError(f"unknown gamepad model '{self.gamepad}'")
        for code in self.data.axes:
            control = model.control(code)
            if control is None or not control.is_axis:
                raise ValueError(f"'{code}' is not an axis of the {model.label}")
        for code in self.data.buttons:
            control = model.control(code)
            if control is None or control.is_axis:
                raise ValueError(f"'{code}' is not a button of the {model.label}")
        return self


class InputProfileCreate(InputProfileUpdate):
    id: Identifier


class InputProfileOut(InputProfileUpdate):
    id: str
    # Stations that use this profile.
    stations: list[str] = Field(default_factory=list)


class StationControlIn(StrictModel):
    # None: the agent's built-in profile.
    profile_id: Identifier | None = None
    # Video output whose camera the gamepad drives (ADR 0016).
    output: Annotated[int, Field(ge=1)] = 1


class StationControlOut(StationControlIn):
    pass


class ConfigControl(StrictModel):
    """How the station reaches the source to drive it (right "control" only)."""

    driver: str
    host: str | None
    port: int | None
    username: str | None
    password: str | None
    options: dict[str, Any]
    # Declarative driver of the Core (ADR 0018): run by the agent's engine.
    # None: a built-in driver of the agent, found by name.
    definition: dict[str, Any] | None = None


class DriverOut(StrictModel):
    """A declarative driver (ADR 0018, docs/drivers/declarative.md)."""

    name: str
    label: str
    definition: dict[str, Any]
    capabilities: dict[str, Any]
    # Sources that use it (a used driver cannot be deleted).
    sources: list[str] = Field(default_factory=list)


class ConfigProfile(ProfileData):
    id: str
    label: str


class ConfigInput(StrictModel):
    """Gamepad of the station: which output it follows and its profile."""

    output: int
    # None: the agent uses its built-in profile.
    profile: ConfigProfile | None


class RightLevels(StrictModel):
    decode: bool
    view: bool
    control: bool


class ConfigSource(StrictModel):
    id: str
    label: str
    position: int
    rights: RightLevels
    media: ConfigMedia
    # Only with the "control" right and a driver (not "none").
    control: ConfigControl | None = None


class SelectionIn(StrictModel):
    source_id: Identifier


class OutputSelection(StrictModel):
    output: int
    # None: the Core has not chosen a source for this output.
    source_id: str | None


Tally = Literal["off", "pvw", "pgm"]


class TallyIn(StrictModel):
    source_id: Identifier
    tally: Tally


class UmdIn(StrictModel):
    source_id: Identifier
    # Empty or null: back to the source's label. One line, no control character
    # (osmiracam-player.conf is line based).
    text: Annotated[str, Field(max_length=64, pattern=r"^[^\x00-\x1f\x7f]*$")] | None = None


class SourceStateOut(StrictModel):
    source_id: str
    label: str
    tally: Tally
    # Text forced on the UMD (None: the label), and the text actually shown.
    umd: str | None
    umd_text: str


class MatrixSource(StrictModel):
    source_id: str
    label: str


# State of one matrix cell (source x station output), most important first:
# shown: on the output now (reported by the station); pending: chosen by the
# Core, not shown yet; ready: decoded with signal (immediate switch);
# no_signal: decoded, no signal now; idle: may be shown, not decoded now;
# forbidden: no "view" right.
CellState = Literal["shown", "pending", "ready", "no_signal", "idle", "forbidden"]


class MatrixDestination(StrictModel):
    station_id: str
    station_label: str
    output: int
    selected: str | None
    # Sources this output may show (station has the "view" right on them).
    allowed: list[str]
    # The station reported its status recently.
    online: bool = False
    # What the station reports for this output (None: unknown, e.g. offline).
    connected: bool | None = None
    screen: str | None = None
    shown: str | None = None
    # source id -> state of the cell (every source of the matrix).
    cells: dict[str, CellState] = Field(default_factory=dict)


class Matrix(StrictModel):
    """Routing matrix: sources x destinations (station outputs)."""

    sources: list[MatrixSource]
    destinations: list[MatrixDestination]


class LenientModel(BaseModel):
    # Sent by the stations: a newer agent may add fields, an older Core ignores them.
    model_config = ConfigDict(extra="ignore")


class PlayerSrt(LenientModel):
    """SRT figures seen by the station (receiver side, ADR 0013). Counters
    are cumulative since the connection started."""

    rtt_ms: float | None = None
    recv_mbps: float | None = None
    bandwidth_mbps: float | None = None
    latency_ms: int | None = None  # negotiated with the sender
    buffer_ms: int | None = None
    packets: int | None = None
    lost: int | None = None
    retrans: int | None = None
    dropped: int | None = None  # never arrived in time: picture damage
    belated: int | None = None


class PlayerSource(LenientModel):
    source_id: str
    state: str | None = None
    fps: float | None = None
    mbps: float | None = None
    width: int | None = None
    height: int | None = None
    connects: int | None = None
    decode_errors: int | None = None
    last_error: str | None = None
    srt: PlayerSrt | None = None  # None: not connected, or an older player


class PlayerOutput(LenientModel):
    """One video output of the station, as its player reports it."""

    output: int
    connected: bool | None = None  # a screen was found when the player started
    screen: str | None = None  # "HDMI-A-1 1920x1080@50", None without a screen
    selected_source: str | None = None  # chosen by the Core, as the station knows it
    shown_source: str | None = None  # actually on this output


class PlayerStatus(LenientModel):
    running: bool = False
    shown_source: str | None = None  # output 1
    sources: list[PlayerSource] = Field(default_factory=list)
    # Empty: older agent (only shown_source, for output 1).
    outputs: list[PlayerOutput] = Field(default_factory=list)


class DriverOption(LenientModel):
    """One setting of a camera driver, as the agent describes it (control.options)."""

    name: str
    type: str = "str"  # int | float | bool | str | choice
    label: str = ""
    default: Any = None
    choices: list[str] = Field(default_factory=list)


class DriverInfo(LenientModel):
    """A camera driver an agent knows (osmiracam_agent.control.drivers)."""

    name: str
    label: str = ""
    capabilities: dict[str, Any] = Field(default_factory=dict)
    options: list[DriverOption] = Field(default_factory=list)


class InputInfo(LenientModel):
    """A family of input devices an agent can read (evdev...)."""

    name: str
    label: str = ""


class GamepadInfo(LenientModel):
    """A gamepad model an agent knows, with its controls."""

    id: str
    label: str = ""
    usb_ids: list[str] = Field(default_factory=list)
    controls: list[dict[str, Any]] = Field(default_factory=list)


class Catalog(LenientModel):
    """What an agent can do, sent in its status (ADR 0015)."""

    drivers: list[DriverInfo] = Field(default_factory=list)
    inputs: list[InputInfo] = Field(default_factory=list)
    gamepads: list[GamepadInfo] = Field(default_factory=list)
    # Engines for the declarative drivers of the Core, with their version
    # ({"http": 1}); empty: agent older than ADR 0018.
    engines: dict[str, int] = Field(default_factory=dict)


class StationStatusIn(LenientModel):
    """Status a station sends every few seconds; it is also its heartbeat."""

    agent_version: str
    hostname: str | None = None
    addresses: list[str] = Field(default_factory=list)
    # Version of the configuration the station applies.
    config_version: str | None = None
    # Source the Core chose for output 1, as the station knows it.
    selected_source: str | None = None
    player: PlayerStatus = Field(default_factory=PlayerStatus)
    # Model, architecture, RAM, OS, kernel...
    hardware: dict[str, Any] = Field(default_factory=dict)
    # Temperature, free memory, CMA, uptime...
    system: dict[str, Any] = Field(default_factory=dict)
    # CPU, load, frequency, power flags, memory, CMA, disk, network, processes.
    metrics: dict[str, Any] = Field(default_factory=dict)
    # Drivers, input types, gamepad models. None: older agent, the Core keeps
    # the last catalog it received (table station_catalog).
    catalog: Catalog | None = None


class StationStatusOut(StrictModel):
    station_id: str
    online: bool
    # ISO 8601 UTC time of the last status, None if never seen.
    last_seen: str | None
    seconds_since: float | None
    # Does the station run the current configuration? None if unknown.
    config_up_to_date: bool | None
    status: StationStatusIn | None


class StationCatalogOut(StrictModel):
    """Last catalog a station reported."""

    station_id: str
    # ISO 8601 UTC time it was received.
    received_at: str
    agent_version: str | None
    catalog: Catalog


class KnownDriver(DriverInfo):
    """A driver reported by at least one station (most recent description),
    or a declarative driver of the Core (`declarative`, ADR 0018)."""

    stations: list[str] = Field(default_factory=list)
    declarative: bool = False


class CatalogOut(StrictModel):
    """Union of the station catalogs: what the Core offers in its forms."""

    drivers: list[KnownDriver]
    stations: list[StationCatalogOut]


class StationConfig(StrictModel):
    """Everything a station needs to run on its own. See docs/api.md."""

    station: StationOut
    # "sha256:<hex>" fingerprint of the rest of the document.
    version: str
    sources: list[ConfigSource]
    input: ConfigInput


class MediaServerUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    api_url: Annotated[str, Field(pattern=r"^https?://", max_length=300)]
    # host:port where stations read SRT; empty: API host and port 8890.
    srt_address: Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-\[\]]+:\d{1,5}$")] | None = None
    api_username: Annotated[str, Field(max_length=100)] | None = None
    # Write-only. On update: absent or null keeps it, "" clears it.
    api_password: Annotated[str, Field(max_length=200)] | None = None
    enabled: bool = True


class MediaServerCreate(MediaServerUpdate):
    id: Identifier


class MediaServerState(StrictModel):
    """What the collector last saw of this server."""

    reachable: bool | None  # None: not polled yet
    last_ok: str | None
    last_error: str | None
    version: str | None
    paths: int


class MediaServerOut(StrictModel):
    id: str
    label: str
    api_url: str
    srt_address: str
    api_username: str | None
    password_set: bool
    enabled: bool
    state: MediaServerState


class SrtLink(StrictModel):
    """Latest state of one SRT link, with rates over the last interval."""

    link: Literal["source", "station"]
    server_id: str
    path: str
    source_id: str | None
    station_id: str | None
    remote_addr: str | None
    seen: str  # ISO 8601 UTC
    seconds_since: float
    rtt_ms: float | None
    mbps: float | None
    link_capacity_mbps: float | None
    buffer_ms: float | None
    # Over the last interval (None for the first sample of a connection).
    interval_s: float | None
    loss_percent: float | None
    retrans_per_s: float | None
    dropped: int | None
    # Since the connection started.
    packets: int | None
    packets_lost: int | None
    packets_retrans: int | None
    packets_dropped: int | None


class ExposedPath(StrictModel):
    """A media exposed by a media server, read live from its API."""

    name: str
    ready: bool
    source_type: str | None
    codec: str | None
    width: int | None
    height: int | None
    readers: int
    # Sources of the Core already using this path.
    sources: list[str] = Field(default_factory=list)


class ExposedMedia(StrictModel):
    server_id: str
    reachable: bool
    error: str | None
    # host:port read in the MediaMTX configuration (srtAddress).
    srt_address_detected: str | None
    paths: list[ExposedPath]


LinkKind = Literal["source_server", "server_station", "source_station"]


class LinkSummary(StrictModel):
    """One link (pair of ends) over a period, all its connections together.

    source_server: source -> media server (MediaMTX, receiver side);
    server_station: media server -> station (MediaMTX sender side, plus what
    the station reports); source_station: direct, station reports only.
    """

    id: str
    kind: LinkKind
    source_id: str | None
    server_id: str | None
    path: str | None
    station_id: str | None
    active: bool
    first_seen: str
    last_seen: str
    duration_s: float
    # SRT, from the media server (None for direct links).
    connections: int | None
    packets: int | None
    packets_lost: int | None
    packets_retrans: int | None
    packets_dropped: int | None
    loss_percent: float | None
    rtt_avg_ms: float | None
    rtt_max_ms: float | None
    mbps_avg: float | None
    # SRT seen by the station (receiver side, ADR 0013); None when the
    # station does not report it (source -> server links, older players).
    station_packets: int | None
    station_lost: int | None
    station_retrans: int | None
    station_dropped: int | None
    station_loss_percent: float | None
    station_rtt_avg_ms: float | None
    station_latency_ms: int | None  # last negotiated SRT latency
    # What the station reports (None for source -> server links).
    fps_avg: float | None
    fps_min: float | None
    no_picture_s: float | None
    decode_errors: int | None
    reconnects: int | None


class LinkSeries(StrictModel):
    """Time series of one link, in buckets (None: no data in the bucket)."""

    id: str
    bucket_s: float
    t: list[float]  # bucket start, seconds since the epoch
    rtt_ms: list[float | None]
    mbps: list[float | None]
    loss_percent: list[float | None]
    retrans_per_s: list[float | None]
    dropped: list[int | None]
    fps: list[float | None]
    station_mbps: list[float | None]
    decode_errors: list[int | None]
    # SRT seen by the station (receiver side).
    station_rtt_ms: list[float | None]
    station_loss_percent: list[float | None]
    station_retrans_per_s: list[float | None]
    station_dropped: list[int | None]


class StationMetricsSeries(StrictModel):
    """Curves of a station's system figures, in time buckets (None: no data)."""

    station_id: str
    bucket_s: float
    t: list[float]
    # cpu_pct, load1, cpu_mhz, temp_c, mem_available_mb (min), swap_used_mb,
    # cma_free_mb (min), disk_used_pct, ptzview_cpu_pct, ptzview_rss_mb,
    # agent_rss_mb, under_voltage (0/1), throttled (0/1: capped, throttled or
    # temperature limit)
    series: dict[str, list[float | None]]
    # interface -> rx_mbps, tx_mbps, rx_dropped, errors
    net: dict[str, dict[str, list[float | None]]]
    # source -> fps, decode_errors, srt_dropped, srt_loss_percent
    sources: dict[str, dict[str, list[float | None]]]
    # Latest row (None if the station never sent figures) and its age.
    latest: dict[str, Any] | None
    # Over the period: cpu_max, temp_max, cma_free_min, mem_available_min,
    # under_voltage_s, throttled_s, reboots, samples.
    summary: dict[str, Any]
