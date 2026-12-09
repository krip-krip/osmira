"""Database tables. See docs/data-model.md."""

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from osmiracore.db import Base


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str] = mapped_column(unique=True)  # unique per type (ADR 0023)

    # Media block: how an instance receives the stream.
    # Type of stream; only "srt" for now (ADR 0017).
    media_type: Mapped[str] = mapped_column(default="srt")
    # Path: "media_server" (a stream of a MediaMTX, an instance of module mediamtx)
    # or "direct" (from the source).
    media_path: Mapped[str] = mapped_column(default="direct")
    media_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("instances.id", ondelete="RESTRICT")
    )
    media_stream_id: Mapped[str | None]
    # Direct: "caller" (the instance calls the source) or "listener" (the source
    # calls the instance).
    direct_mode: Mapped[str | None]
    direct_host: Mapped[str | None]
    direct_port: Mapped[int | None]
    media_instance: Mapped["Instance | None"] = relationship(lazy="joined")
    # URL imposed by the user instead of the computed one (None: computed).
    srt_url_override: Mapped[str | None]
    # Effective URL sent to the instances: the override, or the computed URL.
    media_srt_url: Mapped[str]
    media_latency_ms: Mapped[int]
    # Expected codec; None = auto (taken from the stream).
    media_codec: Mapped[str | None]

    # Control block: how an instance drives the source (directly, never via the Core).
    control_driver: Mapped[str]
    control_host: Mapped[str | None]
    control_port: Mapped[int | None]
    control_username: Mapped[str | None]
    control_password: Mapped[str | None]
    control_options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Driver(Base):
    """Declarative camera driver written in the Core (ADR 0018): a JSON
    definition sent to the instances with the control block."""

    __tablename__ = "drivers"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str]
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)


class Node(Base):
    """A machine of the system (ADR 0019): a Raspberry Pi, a PC, a server.
    Its agent is the only program that talks to the Core."""

    __tablename__ = "nodes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # default: hostname
    label: Mapped[str]
    # Streams the node can decode permanently, all instances together (ADR 0002).
    max_decoders: Mapped[int]
    # Physical video outputs (HDMI), shared by its instances.
    outputs: Mapped[int] = mapped_column(default=1)
    # Limits added later (no row: defaults); see NodeLimits.
    limits: Mapped["NodeLimits | None"] = relationship(
        lazy="joined", cascade="all, delete-orphan", uselist=False
    )


class NodeLimits(Base):
    """Capacities of a node beyond max_decoders. No row: the defaults.

    A table of its own rather than columns of "nodes": no migrations yet
    (ADR 0008), existing databases keep working.
    """

    __tablename__ = "node_limits"

    node_id: Mapped[str] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True
    )
    # H.264 sources decoded at once, all instances together (ADR 0020): one
    # H.264 1080p50 next to three HEVC on a Pi 4.
    max_h264_decoders: Mapped[int]


class Instance(Base):
    """A running copy of a module on a node (ADR 0019), e.g. the OsmiraCam
    instance "cam-op1" ("poste cadreur" in the interface). Its id is unique
    in the whole system."""

    __tablename__ = "instances"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str] = mapped_column(unique=True)  # unique per type (ADR 0023)
    module: Mapped[str] = mapped_column(default="osmiracam")
    # None: an instance the Core reaches itself (module mediamtx).
    node_id: Mapped[str | None] = mapped_column(ForeignKey("nodes.id", ondelete="RESTRICT"))
    # Video outputs it uses (destinations of the matrix), within the node's.
    outputs: Mapped[int] = mapped_column(default=1)
    # A disabled instance is not sent to its node (nor read by the Core).
    enabled: Mapped[bool] = mapped_column(default=True)
    # Settings of the module (schemas.MediaMtxSettings for mediamtx), secrets included.
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Right(Base):
    """What an instance may do with a source. No row means no right."""

    __tablename__ = "rights"
    __table_args__ = (UniqueConstraint("instance_id", "position"),)

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[str] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True
    )
    # Source order on the instance (cam1..camN in the player).
    position: Mapped[int]
    decode: Mapped[bool]
    view: Mapped[bool]
    control: Mapped[bool]


class Selection(Base):
    """Source shown on an instance output, as chosen from the Core (ADR 0009).

    Runtime state, not part of the versioned configuration. No row means
    the Core has not chosen a source for this output.
    """

    __tablename__ = "selections"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), primary_key=True
    )
    output: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))


class SourceState(Base):
    """Tally and UMD of a source, set from the web page or by a module (mixer)
    and pushed to the instances over SSE.

    Runtime state, not part of the versioned configuration. No row means
    tally off and the source's label on the UMD.
    """

    __tablename__ = "source_states"

    source_id: Mapped[str] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True
    )
    tally: Mapped[str] = mapped_column(default="off")  # "off" | "pvw" | "pgm"
    # Text forced on the UMD; None: the source's label.
    umd: Mapped[str | None]


class NodeStatus(Base):
    """Last status reported by a node's agent (POST /api/nodes/{id}/status),
    with what each of its instances reports.

    Kept in the database so that "last seen" survives a Core restart.
    """

    __tablename__ = "node_status"

    node_id: Mapped[str] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True
    )
    # Core clock, seconds since the epoch (UTC).
    received_at: Mapped[float]
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class NodeCatalog(Base):
    """Last catalog a node reported in its status: its adapters and what they
    offer (drivers, inputs, gamepads...).

    Kept apart from node_status: a status without catalog does not erase it,
    and it stays known while the node is off.
    """

    __tablename__ = "node_catalog"

    node_id: Mapped[str] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True
    )
    received_at: Mapped[float]  # Core clock, seconds since the epoch (UTC)
    agent_version: Mapped[str | None]
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)  # schemas.Catalog


class SrtSample(Base):
    """One reading of one SRT link, every few seconds (ADR 0010).

    link = "source": source -> media server (the server receives);
    link = "instance": media server -> instance (the server sends).
    The media server is an instance of module mediamtx (media_instance_id).
    Counters are cumulative since the connection started, as MediaMTX gives
    them; rates over an interval come from two consecutive samples.
    """

    __tablename__ = "srt_samples"
    __table_args__ = (
        Index("ix_srt_samples_ts", "ts"),
        Index("ix_srt_samples_source", "source_id", "ts"),
        Index("ix_srt_samples_instance", "instance_id", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[float]  # Core clock, seconds since the epoch (UTC)
    media_instance_id: Mapped[str]
    link: Mapped[str]
    path: Mapped[str]
    # Not foreign keys: samples outlive the sources and instances they describe.
    source_id: Mapped[str | None]
    instance_id: Mapped[str | None]
    connection_id: Mapped[str | None]
    remote_addr: Mapped[str | None]
    rtt_ms: Mapped[float | None]
    mbps: Mapped[float | None]  # receive rate (source link) or send rate (instance link)
    link_capacity_mbps: Mapped[float | None]
    packets: Mapped[int | None]  # received (source link) or sent (instance link)
    packets_lost: Mapped[int | None]
    packets_retrans: Mapped[int | None]
    # Too late to be played: picture damage. Source link: packets received
    # after their play time (belated, a minimum); instance link: dropped by the
    # sender. Rows stored before this fix (2026-11-28) hold MediaMTX's packetsReceivedDrop
    # (mostly duplicates) on the source link.
    packets_dropped: Mapped[int | None]
    buffer_ms: Mapped[float | None]


class InstanceSample(Base):
    """What an instance reports about each stream it receives, every few
    seconds (from its node's status). Gives the receiver side of every link,
    and the only statistics of direct source -> instance links.

    source_id None: figures of the instance's node (temperature, free CMA).
    """

    __tablename__ = "instance_samples"
    __table_args__ = (
        Index("ix_instance_samples_ts", "ts"),
        Index("ix_instance_samples_instance", "instance_id", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[float]  # Core clock when the status was received
    instance_id: Mapped[str]
    source_id: Mapped[str | None]
    # How the source reached the instance at that time (None, None: direct).
    via_instance_id: Mapped[str | None]
    via_path: Mapped[str | None]
    state: Mapped[str | None]
    fps: Mapped[float | None]
    mbps: Mapped[float | None]
    width: Mapped[int | None]
    height: Mapped[int | None]
    connects: Mapped[int | None]  # cumulative since the player started
    decode_errors: Mapped[int | None]  # cumulative since the player started
    # SRT seen by the instance (receiver side, ADR 0013); counters cumulative
    # since the connection started (a new connection: connects changes).
    srt_rtt_ms: Mapped[float | None]
    srt_mbps: Mapped[float | None]
    srt_bandwidth_mbps: Mapped[float | None]
    srt_latency_ms: Mapped[int | None]
    srt_buffer_ms: Mapped[int | None]
    srt_packets: Mapped[int | None]
    srt_lost: Mapped[int | None]
    srt_retrans: Mapped[int | None]
    srt_dropped: Mapped[int | None]  # too late to be played: picture damage
    srt_belated: Mapped[int | None]
    temp_c: Mapped[float | None]
    cma_free_mb: Mapped[float | None]


class NodeMetric(Base):
    """System figures of a node, one row per status (every few seconds)."""

    __tablename__ = "node_metrics"
    __table_args__ = (Index("ix_node_metrics_node", "node_id", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[float]
    node_id: Mapped[str]
    cpu_pct: Mapped[float | None]
    load1: Mapped[float | None]
    cpu_mhz: Mapped[int | None]
    temp_c: Mapped[float | None]
    # Raspberry Pi flags: bit 0 under-voltage, 1 frequency capped, 2 throttled,
    # 3 soft temperature limit (now); bits 16-19: the same since boot.
    throttled: Mapped[int | None]
    mem_total_mb: Mapped[int | None]
    mem_available_mb: Mapped[int | None]
    swap_used_mb: Mapped[int | None]
    cma_total_mb: Mapped[int | None]
    cma_free_mb: Mapped[int | None]
    disk_used_pct: Mapped[float | None]
    uptime_s: Mapped[int | None]
    agent_cpu_pct: Mapped[float | None]
    agent_rss_mb: Mapped[float | None]
    # Programs the modules asked to follow: {name: {cpu_pct, rss_mb}}
    # (e.g. "osmiracam-player").
    processes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Per interface: rx_mbps, tx_mbps, rx_dropped, errors (since the last row).
    net: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class InputProfile(Base):
    """A gamepad profile of the library (ADR 0016): mapping, sensitivity, rumble."""

    __tablename__ = "input_profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    label: Mapped[str]
    gamepad: Mapped[str]  # gamepad model, osmiracore.gamepads ("ds4")
    # ProfileData: match, long_press_s, rumble, axes, buttons (docs/api.md).
    data: Mapped[dict[str, Any]] = mapped_column(JSON)


class InstanceControl(Base):
    """Gamepad settings of an instance. No row: built-in profile, output 1.

    A table of its own rather than columns of "instances": no migrations yet
    (ADR 0008), existing databases keep working.
    """

    __tablename__ = "instance_control"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), primary_key=True
    )
    # None: the agent's built-in profile.
    profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("input_profiles.id", ondelete="SET NULL")
    )
    # Video output whose camera the gamepad drives.
    output: Mapped[int] = mapped_column(default=1)
