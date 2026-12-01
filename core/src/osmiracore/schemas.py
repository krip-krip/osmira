"""API request and response bodies (Pydantic). See docs/api.md."""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

# Text identifiers chosen by the user: cam1, panelTest...
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")]


class StrictModel(BaseModel):
    # Reject unknown fields: a typo in a curl command must not be silently ignored.
    model_config = ConfigDict(extra="forbid")


SrtUrl = Annotated[str, Field(pattern=r"^srt://", max_length=500)]


class Media(StrictModel):
    """How the instances receive the picture.

    via "media_server": a path of a media server, an instance of module
    mediamtx (the instance calls it).
    via "direct": straight from the source, the instance as SRT caller (it
    calls host:port) or listener (it waits for the source on port).
    srt_url: send it only to impose a URL instead of the computed one; null or
    the computed URL itself means "use the computed URL".
    """

    # Type of stream: only SRT for now, others may come (ADR 0017).
    type: Literal["srt"] = "srt"
    via: Literal["media_server", "direct"] = "direct"
    media_instance_id: Identifier | None = None
    path: Annotated[str, Field(pattern=r"^[^\s:?&]{1,200}$")] | None = None
    mode: Literal["caller", "listener"] = "caller"
    host: Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-\[\]:]{1,253}$")] | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    srt_url: SrtUrl | None = None
    latency_ms: Annotated[int, Field(ge=0, le=10_000)] = 20
    # Expected format. None = auto: nothing declared, the instances play what
    # they receive and the Core shows what was actually received.
    codec: Literal["hevc", "h264"] | None = None
    width: Annotated[int, Field(gt=0, le=7680)] | None = None
    height: Annotated[int, Field(gt=0, le=4320)] | None = None
    fps: Annotated[int, Field(gt=0, le=120)] | None = None

    @model_validator(mode="after")
    def check_via(self) -> Self:
        if self.via == "media_server":
            if not self.media_instance_id:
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
    # Effective URL sent to the instances (override or computed).
    srt_url: str
    # URL computed from "via" (None if it cannot be computed).
    srt_url_computed: str | None
    srt_url_overridden: bool

    @model_validator(mode="after")
    def check_via(self) -> Self:  # stored data is already valid
        return self


class ConfigMedia(StrictModel):
    """What an instance needs to receive the stream."""

    type: str
    srt_url: str
    latency_ms: int
    codec: str | None
    width: int | None
    height: int | None
    fps: int | None


class ReceivedMedia(StrictModel):
    """Format actually received by an instance (from its status report)."""

    instance_id: str
    width: int | None
    height: int | None
    fps: float | None
    codec: str | None = None  # "hevc", "h264" (None: an older player)
    # Seconds since that instance reported it.
    seconds_since: float


class ServerStream(StrictModel):
    """The source's stream as the media server sees it."""

    media_instance_id: str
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
    # What online instances actually receive (None: no instance streams it now).
    received: ReceivedMedia | None = None
    # The stream as the media server sees it (None: no media server knows it).
    server_stream: ServerStream | None = None
    # Declared values that differ from what is received.
    warnings: list[str] = Field(default_factory=list)


class NodeUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    # Hardware capacity of this node, all its instances together (4 for a
    # Pi 4 in 1080p50); no global limit.
    max_decoders: Annotated[int, Field(ge=0)] = 4
    # Among them, H.264 sources (ADR 0020): 1 on a Pi 4 (with 3 HEVC 1080p50).
    max_h264_decoders: Annotated[int, Field(ge=0)] = 1
    # Physical video outputs (HDMI), shared by its instances.
    outputs: Annotated[int, Field(ge=0)] = 1


class NodeCreate(NodeUpdate):
    id: Identifier


class NodeOut(NodeUpdate):
    id: str


# Modules an instance may run (ADR 0019); more come with their adapters.
Module = Literal["osmiracam", "mediamtx"]


class MediaMtxSettings(StrictModel):
    """Settings of a mediamtx instance: a MediaMTX server (ADR 0010, ADR 0019).

    Read directly (no node): the Core calls api_url. Read through an agent
    (node_id set): the agent of that node calls api_url, as seen from there.
    """

    # MediaMTX API, e.g. http://192.168.104.253:9997. Required when the Core
    # reads it; through an agent, empty = http://127.0.0.1:9997.
    api_url: Annotated[str, Field(pattern=r"^https?://", max_length=300)] | None = None
    # host:port where instances read SRT. Empty when the Core reads it: API
    # host and port 8890; required through an agent (the Core cannot guess it).
    srt_address: Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-\[\]]+:\d{1,5}$")] | None = None
    api_username: Annotated[str, Field(max_length=100)] | None = None
    # Write-only. On update: absent or null keeps it, "" clears it.
    api_password: Annotated[str, Field(max_length=200)] | None = None


class InstanceUpdate(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=64)]
    # The node that runs it. None: an instance the Core reaches itself, only
    # for module mediamtx for now (ADR 0019).
    node_id: Identifier | None = None
    module: Module = "osmiracam"
    # Video outputs it uses (destinations in the matrix), within the node's.
    # None: the module's default (osmiracam 1, mediamtx 0).
    outputs: Annotated[int, Field(ge=0)] | None = None
    # A disabled instance is not sent to its node (nor read by the Core).
    enabled: bool = True
    # Settings of the module: none for osmiracam, MediaMtxSettings for mediamtx.
    settings: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_module(self) -> Self:
        if self.module == "osmiracam":
            if self.node_id is None:
                raise ValueError("an osmiracam instance needs a node")
            if self.outputs is None:
                self.outputs = 1
            elif self.outputs < 1:
                raise ValueError("outputs: an osmiracam instance uses at least 1")
            if self.settings:
                raise ValueError("an osmiracam instance takes no settings")
        else:
            if self.outputs:
                raise ValueError("outputs: a mediamtx instance has none")
            self.outputs = 0
            try:
                checked = MediaMtxSettings.model_validate(self.settings)
            except ValidationError as exc:
                raise ValueError(
                    "; ".join(
                        f"settings {'.'.join(str(x) for x in e['loc'])}: {e['msg']}"
                        for e in exc.errors()
                    )
                ) from exc
            if self.node_id is None and not checked.api_url:
                raise ValueError("settings api_url: required when the Core reads MediaMTX itself")
            if self.node_id is not None and not checked.srt_address:
                raise ValueError(
                    "settings srt_address: required when an agent reads MediaMTX "
                    "(the address where instances read SRT, e.g. 192.168.104.253:8890)"
                )
            self.settings = checked.model_dump()
        return self


class InstanceCreate(InstanceUpdate):
    # Unique in the whole system (ADR 0019).
    id: Identifier


class InstanceOut(StrictModel):
    id: str
    label: str
    node_id: str | None
    module: Module
    outputs: int
    enabled: bool
    # Without secrets: mediamtx gives password_set instead of api_password.
    settings: dict[str, Any]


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


# --- input profiles (ADR 0016; format of osmiracam/control/mapping.py) ------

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
    """What the instances receive: the mapping of one gamepad model."""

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
    # Instances that use this profile.
    instances: list[str] = Field(default_factory=list)


class InstanceControlIn(StrictModel):
    # None: the agent's built-in profile.
    profile_id: Identifier | None = None
    # Video output whose camera the gamepad drives (ADR 0016).
    output: Annotated[int, Field(ge=1)] = 1


class InstanceControlOut(InstanceControlIn):
    pass


class ConfigControl(StrictModel):
    """How the instance reaches the source to drive it (right "control" only)."""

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
    """Gamepad of the instance: which output it follows and its profile."""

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


# State of one matrix cell (source x instance output), most important first:
# shown: on the output now (reported by the instance); pending: chosen by the
# Core, not shown yet; ready: decoded with signal (immediate switch);
# no_signal: decoded, no signal now; idle: may be shown, not decoded now;
# forbidden: no "view" right.
CellState = Literal["shown", "pending", "ready", "no_signal", "idle", "forbidden"]


class MatrixDestination(StrictModel):
    instance_id: str
    instance_label: str
    output: int
    selected: str | None
    # Sources this output may show (instance has the "view" right on them).
    allowed: list[str]
    # The instance reported its status recently.
    online: bool = False
    # What the instance reports for this output (None: unknown, e.g. offline).
    connected: bool | None = None
    screen: str | None = None
    shown: str | None = None
    # source id -> state of the cell (every source of the matrix).
    cells: dict[str, CellState] = Field(default_factory=dict)


class Matrix(StrictModel):
    """Routing matrix: sources x destinations (instance outputs)."""

    sources: list[MatrixSource]
    destinations: list[MatrixDestination]


class LenientModel(BaseModel):
    # Sent by the instances: a newer agent may add fields, an older Core ignores them.
    model_config = ConfigDict(extra="ignore")


class PlayerSrt(LenientModel):
    """SRT figures seen by the instance (receiver side, ADR 0013). Counters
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
    codec: str | None = None  # "hevc", "h264"; None or "": not known yet, older player
    decoder: str | None = None  # FFmpeg decoder, e.g. "h264_v4l2m2m"
    last_error: str | None = None
    srt: PlayerSrt | None = None  # None: not connected, or an older player


class PlayerOutput(LenientModel):
    """One video output of the instance, as its player reports it."""

    output: int
    connected: bool | None = None  # a screen was found when the player started
    screen: str | None = None  # "HDMI-A-1 1920x1080@50", None without a screen
    selected_source: str | None = None  # chosen by the Core, as the instance knows it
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
    """A camera driver an agent knows (osmiracam.control.drivers)."""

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


class InstanceRuntime(LenientModel):
    """What an OsmiraCam instance reports (its adapter's status)."""

    # Version of the configuration the instance applies.
    config_version: str | None = None
    # Source the Core chose for output 1, as the instance knows it.
    selected_source: str | None = None
    player: PlayerStatus = Field(default_factory=PlayerStatus)
    # Gamepad and controlled camera (None: camera control off).
    control: dict[str, Any] | None = None
    # A mediamtx instance: the MediaMTX API answers as read by the agent
    # (reachable, error, info, config, paths, static_sources, srtconns).
    mediamtx: dict[str, Any] | None = None


class InstanceReport(LenientModel):
    """One instance in its node's status."""

    id: str
    module: str = ""
    # "running", "failed", "missing" (no adapter on the node), "idle", "stopped".
    state: str = ""
    config_version: str | None = None
    error: str | None = None
    status: InstanceRuntime = Field(default_factory=InstanceRuntime)


class NodeStatusIn(LenientModel):
    """Status a node's agent sends every few seconds; it is also its heartbeat."""

    agent_version: str
    hostname: str | None = None
    addresses: list[str] = Field(default_factory=list)
    # Version of the node configuration the agent applies.
    config_version: str | None = None
    # Model, architecture, RAM, OS, kernel...
    hardware: dict[str, Any] = Field(default_factory=dict)
    # Temperature, free memory, CMA, uptime...
    system: dict[str, Any] = Field(default_factory=dict)
    # CPU, load, frequency, power flags, memory, CMA, disk, network, processes.
    metrics: dict[str, Any] = Field(default_factory=dict)
    # Adapters and what they offer (drivers, input types, gamepad models).
    # None: the Core keeps the last catalog it received (table node_catalog).
    catalog: Catalog | None = None
    instances: list[InstanceReport] = Field(default_factory=list)

    def instance(self, instance_id: str) -> InstanceReport | None:
        return next((i for i in self.instances if i.id == instance_id), None)


class NodeStatusOut(StrictModel):
    node_id: str
    online: bool
    # ISO 8601 UTC time of the last status, None if never seen.
    last_seen: str | None
    seconds_since: float | None
    # Does the node run the current configuration? None if unknown.
    config_up_to_date: bool | None
    status: NodeStatusIn | None


class NodeCatalogOut(StrictModel):
    """Last catalog a node reported."""

    node_id: str
    # ISO 8601 UTC time it was received.
    received_at: str
    agent_version: str | None
    catalog: Catalog


class KnownDriver(DriverInfo):
    """A driver reported by at least one node (most recent description),
    or a declarative driver of the Core (`declarative`, ADR 0018)."""

    nodes: list[str] = Field(default_factory=list)
    declarative: bool = False


class CatalogOut(StrictModel):
    """Union of the node catalogs: what the Core offers in its forms."""

    drivers: list[KnownDriver]
    nodes: list[NodeCatalogOut]


class ConfigInstanceHeader(StrictModel):
    id: str
    label: str
    outputs: int


class InstanceConfig(StrictModel):
    """Everything an OsmiraCam instance needs to run on its own. See docs/api.md."""

    instance: ConfigInstanceHeader
    # "sha256:<hex>" fingerprint of the rest of the document.
    version: str
    sources: list[ConfigSource]
    input: ConfigInput


class MediaMtxConfig(StrictModel):
    """What the agent needs to read a MediaMTX server (credentials included)."""

    instance: ConfigInstanceHeader
    version: str
    api_url: str
    api_username: str | None
    api_password: str | None


class NodeConfigInstance(StrictModel):
    id: str
    module: str
    version: str  # the instance configuration's version
    config: InstanceConfig | MediaMtxConfig


class ConfigNodeHeader(StrictModel):
    id: str
    label: str


class NodeConfig(StrictModel):
    """Configuration of a node: the instances it runs (enabled ones only).
    `version` fingerprints the node and the versions of its instances."""

    node: ConfigNodeHeader
    version: str
    instances: list[NodeConfigInstance]


class MediaMtxState(StrictModel):
    """What the Core last saw of a mediamtx instance, read by itself or by an agent."""

    # "core": the Core calls the MediaMTX API; "agent": the agent of node_id
    # reads it and sends it in its status.
    read_by: Literal["core", "agent"]
    node_id: str | None
    reachable: bool | None  # None: not read yet
    last_ok: str | None
    # Why it is not reachable: MediaMTX error, node offline, module missing...
    last_error: str | None
    version: str | None
    paths: int
    # Age of the last data (agent: of the last status), None if never read.
    seconds_since: float | None = None


class SrtLink(StrictModel):
    """Latest state of one SRT link, with rates over the last interval."""

    link: Literal["source", "instance"]
    media_instance_id: str
    path: str
    source_id: str | None
    instance_id: str | None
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
    media_instance_id: str
    reachable: bool
    error: str | None
    # host:port read in the MediaMTX configuration (srtAddress); through an
    # agent, the port with the host of the configured SRT address.
    srt_address_detected: str | None
    paths: list[ExposedPath]
    # None: read live by the Core; else age of the agent's last report.
    seconds_since: float | None = None


LinkKind = Literal["source_server", "server_instance", "source_instance"]


class LinkSummary(StrictModel):
    """One link (pair of ends) over a period, all its connections together.

    source_server: source -> media server (MediaMTX, receiver side);
    server_instance: media server -> instance (MediaMTX sender side, plus what
    the instance reports); source_instance: direct, instance reports only.
    """

    id: str
    kind: LinkKind
    source_id: str | None
    media_instance_id: str | None
    path: str | None
    instance_id: str | None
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
    # SRT seen by the instance (receiver side, ADR 0013); None when the
    # instance does not report it (source -> server links, older players).
    instance_packets: int | None
    instance_lost: int | None
    instance_retrans: int | None
    instance_dropped: int | None
    instance_loss_percent: float | None
    instance_rtt_avg_ms: float | None
    instance_latency_ms: int | None  # last negotiated SRT latency
    # What the instance reports (None for source -> server links).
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
    instance_mbps: list[float | None]
    decode_errors: list[int | None]
    # SRT seen by the instance (receiver side).
    instance_rtt_ms: list[float | None]
    instance_loss_percent: list[float | None]
    instance_retrans_per_s: list[float | None]
    instance_dropped: list[int | None]


class NodeMetricsSeries(StrictModel):
    """Curves of a node's system figures, in time buckets (None: no data)."""

    node_id: str
    bucket_s: float
    t: list[float]
    # cpu_pct, load1, cpu_mhz, temp_c, mem_available_mb (min), swap_used_mb,
    # cma_free_mb (min), disk_used_pct, player_cpu_pct, player_rss_mb
    # (osmiracam-player), agent_rss_mb, under_voltage (0/1), throttled (0/1:
    # capped, throttled or temperature limit)
    series: dict[str, list[float | None]]
    # interface -> rx_mbps, tx_mbps, rx_dropped, errors
    net: dict[str, dict[str, list[float | None]]]
    # source -> fps, decode_errors, srt_dropped, srt_loss_percent
    sources: dict[str, dict[str, list[float | None]]]
    # Latest row (None if the node never sent figures) and its age.
    latest: dict[str, Any] | None
    # Over the period: cpu_max, temp_max, cma_free_min, mem_available_min,
    # under_voltage_s, throttled_s, reboots, samples.
    summary: dict[str, Any]
