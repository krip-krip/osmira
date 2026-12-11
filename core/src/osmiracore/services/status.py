"""Node status and heartbeat (ADR 0005, ADR 0019: POST /api/nodes/{id}/status).

The agent of a node reports the node's figures and what each of its
instances reports (for OsmiraCam: the player, the streams it receives, the
camera control; for a MediaMTX read through the agent: the API answers,
turned into SRT samples here and not kept in the status).
"""

import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, InstanceSample, Node, NodeMetric, NodeStatus, Source
from osmiracore.schemas import (
    InstanceReport,
    NodeStatusIn,
    NodeStatusOut,
    PlayerOutput,
    PlayerSrt,
    ReceivedMedia,
)
from osmiracore.services import catalog, config, mediamtx, nodes
from osmiracore.services.srt import SrtCollector

# Key under which the agent reports the agent process itself (metrics.processes).
AGENT_PROCESS = "agent"


def record_status(
    session: Session,
    node_id: str,
    data: NodeStatusIn,
    now: float | None = None,
    collector: SrtCollector | None = None,
) -> None:
    nodes.get_node(session, node_id)  # 404 for an unknown node
    received_at = time.time() if now is None else now
    # MediaMTX read by the agent: parsed into samples, only a summary kept.
    _ingest_mediamtx(session, node_id, data, received_at, collector)
    row = session.get(NodeStatus, node_id)
    if row is None:
        row = NodeStatus(node_id=node_id)
        session.add(row)
    row.received_at = received_at
    # The catalog has a table of its own (kept when a status comes without).
    row.payload = data.model_dump(exclude={"catalog"})
    if data.catalog is not None:
        catalog.record(session, node_id, data.catalog, data.agent_version, row.received_at)
    _store_samples(session, data, row.received_at)
    if data.metrics:
        _store_metrics(session, node_id, data.metrics, row.received_at)
    session.commit()


def _ingest_mediamtx(
    session: Session,
    node_id: str,
    data: NodeStatusIn,
    ts: float,
    collector: SrtCollector | None,
) -> None:
    """Hand the MediaMTX answers of this node's mediamtx instances to the
    collector, then replace them by a summary (they are large, every 5 s)."""
    for report in data.instances:
        raw = report.status.mediamtx
        if raw is None:
            continue
        instance = session.get(Instance, report.id)
        if (
            collector is not None
            and instance is not None
            and instance.module == mediamtx.MODULE
            and instance.node_id == node_id
            and instance.enabled
        ):
            collector.ingest_report(session, mediamtx.server_of(instance), raw, ts)
            state = collector.states.get(instance.id)
            if state is not None:  # pulled paths (ADR 0027): kept as reported
                state.pulled = report.status.pulled_paths
                state.configured = report.status.configured_paths
        report.status.mediamtx = {
            "reachable": raw.get("reachable"),
            "error": raw.get("error"),
            "version": (raw.get("info") or {}).get("version"),
            "paths": len(raw.get("paths") or []),
        }


def _store_samples(session: Session, data: NodeStatusIn, ts: float) -> None:
    """Per instance: one sample per received source, plus one for the node's
    figures seen by the instance (temperature, free CMA)."""
    system = data.system
    for report in data.instances:
        if session.get(Instance, report.id) is None:
            continue  # unknown here (deleted meanwhile): nothing to attach it to
        session.add(
            InstanceSample(
                ts=ts,
                instance_id=report.id,
                source_id=None,
                temp_c=_float(system.get("temp_c")),
                cma_free_mb=_float(system.get("cma_free_mb")),
            )
        )
        for cam in report.status.player.sources:
            source = session.get(Source, cam.source_id)
            srt = cam.srt or PlayerSrt()
            session.add(
                InstanceSample(
                    ts=ts,
                    instance_id=report.id,
                    source_id=cam.source_id,
                    via_instance_id=source.media_instance_id if source else None,
                    via_path=source.media_stream_id if source else None,
                    state=cam.state,
                    fps=cam.fps,
                    mbps=cam.mbps,
                    width=cam.width,
                    height=cam.height,
                    connects=cam.connects,
                    decode_errors=cam.decode_errors,
                    srt_rtt_ms=srt.rtt_ms,
                    srt_mbps=srt.recv_mbps,
                    srt_bandwidth_mbps=srt.bandwidth_mbps,
                    srt_latency_ms=srt.latency_ms,
                    srt_buffer_ms=srt.buffer_ms,
                    srt_packets=srt.packets,
                    srt_lost=srt.lost,
                    srt_retrans=srt.retrans,
                    srt_dropped=srt.dropped,
                    srt_belated=srt.belated,
                )
            )


def _store_metrics(session: Session, node_id: str, m: dict[str, Any], ts: float) -> None:
    processes = m.get("processes") if isinstance(m.get("processes"), dict) else {}
    agent = processes.get(AGENT_PROCESS) or {}
    others = {
        name: {"cpu_pct": _float(p.get("cpu_pct")), "rss_mb": _float(p.get("rss_mb"))}
        for name, p in processes.items()
        if name != AGENT_PROCESS and isinstance(p, dict)
    }
    session.add(
        NodeMetric(
            ts=ts,
            node_id=node_id,
            cpu_pct=_float(m.get("cpu_pct")),
            cpu_core_max_pct=_float(m.get("cpu_core_max_pct")),
            load1=_float(m.get("load1")),
            cpu_mhz=_int(m.get("cpu_mhz")),
            temp_c=_float(m.get("temp_c")),
            throttled=_int(m.get("throttled")),
            mem_total_mb=_int(m.get("mem_total_mb")),
            mem_available_mb=_int(m.get("mem_available_mb")),
            swap_used_mb=_int(m.get("swap_used_mb")),
            cma_total_mb=_int(m.get("cma_total_mb")),
            cma_free_mb=_int(m.get("cma_free_mb")),
            disk_used_pct=_float(m.get("disk_used_pct")),
            uptime_s=_int(m.get("uptime_s")),
            agent_cpu_pct=_float(agent.get("cpu_pct")),
            agent_rss_mb=_float(agent.get("rss_mb")),
            processes=others,
            net=m.get("net") if isinstance(m.get("net"), dict) else {},
        )
    )


def _int(value: object) -> int | None:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _float(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def node_status(
    session: Session, node: Node, timeout_s: float, now: float | None = None
) -> NodeStatusOut:
    now = time.time() if now is None else now
    row = session.get(NodeStatus, node.id)
    if row is None:
        return NodeStatusOut(
            node_id=node.id,
            online=False,
            last_seen=None,
            seconds_since=None,
            config_up_to_date=None,
            status=None,
        )
    data = NodeStatusIn.model_validate(row.payload)
    current = config.build_node_config(session, node.id).version
    since = max(0.0, now - row.received_at)
    return NodeStatusOut(
        node_id=node.id,
        online=since <= timeout_s,
        last_seen=datetime.fromtimestamp(row.received_at, UTC).isoformat(timespec="seconds"),
        seconds_since=round(since, 1),
        config_up_to_date=None if data.config_version is None else data.config_version == current,
        status=data,
    )


def _online_reports(
    session: Session, timeout_s: float, now: float | None
) -> Iterator[tuple[NodeStatus, NodeStatusIn]]:
    now = time.time() if now is None else now
    for row in session.scalars(select(NodeStatus)):
        if now - row.received_at <= timeout_s:
            yield row, NodeStatusIn.model_validate(row.payload)


def online_node_ids(session: Session, timeout_s: float, now: float | None = None) -> set[str]:
    return {row.node_id for row, _ in _online_reports(session, timeout_s, now)}


def online_instance_ids(session: Session, timeout_s: float, now: float | None = None) -> set[str]:
    """Instances reported by an online node (whatever their state)."""
    return {
        report.id
        for _, data in _online_reports(session, timeout_s, now)
        for report in data.instances
    }


def instance_reports(
    session: Session, timeout_s: float, now: float | None = None
) -> dict[str, InstanceReport]:
    """Instance id -> what its online node reports about it."""
    return {
        report.id: report
        for _, data in _online_reports(session, timeout_s, now)
        for report in data.instances
    }


def output_states(
    session: Session, timeout_s: float, now: float | None = None
) -> dict[tuple[str, int], PlayerOutput]:
    """(instance id, output) -> what an online instance reports for that output."""
    found: dict[tuple[str, int], PlayerOutput] = {}
    for instance_id, report in instance_reports(session, timeout_s, now).items():
        player = report.status.player
        if not player.running:
            continue
        outputs = player.outputs or [PlayerOutput(output=1, shown_source=player.shown_source)]
        for out in outputs:
            found[(instance_id, out.output)] = out
    return found


def decoded_sources(
    session: Session, timeout_s: float, now: float | None = None
) -> dict[str, dict[str, str | None]]:
    """Instance id -> {source id: player state} for what each online instance
    decodes now (its player inputs, player running)."""
    return {
        instance_id: {s.source_id: s.state for s in report.status.player.sources}
        for instance_id, report in instance_reports(session, timeout_s, now).items()
        if report.status.player.running
    }


def received_media(
    session: Session, timeout_s: float, now: float | None = None
) -> dict[str, ReceivedMedia]:
    """Per source, the format an online instance currently receives (freshest report)."""
    now = time.time() if now is None else now
    found: dict[str, ReceivedMedia] = {}
    for row, data in _online_reports(session, timeout_s, now):
        since = now - row.received_at
        for report in data.instances:
            for cam in report.status.player.sources:
                if not cam.fps:  # no picture right now
                    continue
                previous = found.get(cam.source_id)
                if previous is None or since < previous.seconds_since:
                    found[cam.source_id] = ReceivedMedia(
                        instance_id=report.id,
                        width=cam.width or None,
                        height=cam.height or None,
                        fps=cam.fps,
                        codec=cam.codec or None,
                        seconds_since=round(max(0.0, since), 1),
                    )
    return found
