"""Nodes page: each node with the instances it hosts (NodeGroup component,
docs/design-system/components/NodeGroup). Builds plain view data; the
template only lays it out."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from osmiracore.models import Instance, Node
from osmiracore.schemas import (
    InstanceReport,
    MediaMtxState,
    NodeStatusOut,
    PlayerOutput,
    PlayerStatus,
    SourceStateOut,
)
from osmiracore.services import instances, mediamtx, nodes, tally
from osmiracore.services import status as heartbeat
from osmiracore.services.nodes import CodecOf
from osmiracore.services.srt import SrtCollector
from osmiracore.settings import Settings
from osmiracore.web.templating import ago

CPU_WARN_PCT = 80.0
TEMP_WARN_C = 70.0


@dataclass(frozen=True)
class Badge:
    kind: str  # success | warning | danger | info | neutral (StatusBadge)
    text: str
    title: str | None = None


@dataclass(frozen=True)
class Stat:
    label: str
    value: str
    warn: bool = False
    title: str | None = None
    # Segmented bar: one item per segment, "on" | "warn" | "" (empty).
    segments: list[str] | None = None


@dataclass(frozen=True)
class OutputChip:
    output: int
    text: str  # source shown, or what is wrong
    tally: str | None = None  # "pgm" | "pvw" of the source shown
    problem: bool = False
    title: str | None = None  # screen, or why there is none


@dataclass(frozen=True)
class InstanceCard:
    id: str
    label: str
    module: str
    href: str
    badge: Badge
    facts: list[Stat] = field(default_factory=list)  # exactly three, or none with a note
    note: str | None = None
    outputs: list[OutputChip] = field(default_factory=list)


@dataclass(frozen=True)
class NodeGroup:
    id: str
    label: str
    online: bool
    platform: str
    stats: list[Stat]
    instances: list[InstanceCard]
    badge: Badge | None = None


def node_groups(
    session: Session, settings: Settings, codec_of: CodecOf, collector: SrtCollector
) -> tuple[list[NodeGroup], list[InstanceCard]]:
    """The nodes by id, each with its instances by id; then the instances the
    Core reaches directly (no node: mediamtx read by the Core)."""
    states = {s.source_id: s for s in tally.list_states(session)}
    online = heartbeat.online_node_ids(session, settings.online_timeout_s)

    def card(instance: Instance, report: InstanceReport | None) -> InstanceCard:
        if instance.module == mediamtx.MODULE:
            server = mediamtx.server_of(instance)
            seen = collector.states.get(server.id)
            state = mediamtx.state_of(session, server, seen, settings.online_timeout_s)
            return mediamtx_card(instance, state)
        node_online = instance.node_id in online
        return osmiracam_card(session, instance, report, node_online, states)

    groups: list[NodeGroup] = []
    for node in nodes.list_nodes(session):
        status = heartbeat.node_status(session, node, settings.online_timeout_s)
        reports = {r.id: r for r in status.status.instances} if status.status else {}
        cards = [card(i, reports.get(i.id)) for i in nodes.node_instances(session, node.id)]
        groups.append(node_group(session, node, status, cards, codec_of))
    direct = [
        card(i, None)
        for i in instances.list_instances(session)
        if i.node_id is None and i.module == mediamtx.MODULE
    ]
    return groups, direct


def node_group(
    session: Session,
    node: Node,
    status: NodeStatusOut,
    cards: list[InstanceCard],
    codec_of: CodecOf,
) -> NodeGroup:
    info = status.status
    hardware = info.hardware if info else {}
    parts = (
        hardware.get("model") or hardware.get("arch"),
        hardware.get("os"),
        f"agent {info.agent_version}" if info else None,
    )
    platform = " · ".join(str(part) for part in parts if part)
    if not status.online:
        stats = [
            Stat("Last seen", ago(status.seconds_since), title=status.last_seen),
            Stat("Instances", str(len(cards))),
        ]
        return NodeGroup(
            node.id, node.label, False, platform, stats, cards, Badge("neutral", "Offline")
        )
    metrics: dict[str, Any] = info.metrics if info else {}
    system: dict[str, Any] = info.system if info else {}
    stats = []
    cpu = metrics.get("cpu_pct")
    if cpu is not None:
        stats.append(
            Stat(
                "CPU",
                f"{cpu:.0f} %",
                cpu >= CPU_WARN_PCT,
                segments=_bar(cpu / 100, 5, cpu >= CPU_WARN_PCT),
            )
        )
    temp = metrics.get("temp_c", system.get("temp_c"))
    if temp is not None:
        stats.append(Stat("Temp", f"{temp:.0f} °C", temp >= TEMP_WARN_C))
    # Decoders and outputs only where the node has some (not a MediaMTX PC).
    if node.max_decoders or node.outputs:
        # What the players decode now, as reported (each instance decodes a
        # window of its sources, ADR 0022).
        decoded = [
            source
            for report in (info.instances if info else [])
            if report.status.player.running
            for source in report.status.player.sources
        ]
        decoding = len(decoded)
        h264 = sum(source.codec == nodes.H264 for source in decoded)
        max_h264 = nodes.max_h264(node)
        over = h264 > max_h264 or decoding > node.max_decoders
        stats.append(
            Stat(
                "Decoders",
                f"{decoding} / {node.max_decoders}"
                + (f" · H.264 {h264} / {max_h264}" if h264 else ""),
                over,
                title="decoding now, as reported by the node",
                segments=["warn" if over else "on"] * min(decoding, node.max_decoders)
                + [""] * max(node.max_decoders - decoding, 0),
            )
        )
        used = nodes.used_outputs(session, node.id)
        stats.append(
            Stat(
                "Outputs",
                f"{used} / {node.outputs}",
                segments=["on"] * min(used, node.outputs) + [""] * max(node.outputs - used, 0),
            )
        )
    stats.append(Stat("Heartbeat", ago(status.seconds_since), title=status.last_seen))
    badge = None
    if status.config_up_to_date is False:
        badge = Badge(
            "warning", "Config outdated", "the agent has not applied the last configuration yet"
        )
    return NodeGroup(node.id, node.label, True, platform, stats, cards, badge)


def _bar(ratio: float, segments: int, warn: bool) -> list[str]:
    lit = round(max(0.0, min(ratio, 1.0)) * segments)
    return ["warn" if warn else "on"] * lit + [""] * (segments - lit)


# --- one card per module --------------------------------------------------------


def osmiracam_card(
    session: Session,
    instance: Instance,
    report: InstanceReport | None,
    node_online: bool,
    states: dict[str, SourceStateOut],
) -> InstanceCard:
    href = f"/instances/{instance.id}"
    base = {"id": instance.id, "label": instance.label, "module": instance.module, "href": href}
    if not instance.enabled:
        return InstanceCard(
            **base, badge=Badge("neutral", "Disabled"), note="Disabled: the node does not run it."
        )
    if not node_online:
        return InstanceCard(
            **base, badge=Badge("neutral", "Node offline"), note="Its node does not report."
        )
    if report is None:
        return InstanceCard(
            **base,
            badge=Badge("warning", "Not reported"),
            note="The agent has not reported this instance yet (configuration being applied?).",
        )
    if report.state == "missing":
        return InstanceCard(
            **base,
            badge=Badge("warning", "Not started"),
            note=f"The {instance.module} adapter is missing on this node.",
        )
    if report.state == "failed":
        return InstanceCard(**base, badge=Badge("danger", "Failed"), note=report.error or "Failed.")
    if report.state != "running":
        return InstanceCard(
            **base,
            badge=Badge("warning", report.state.capitalize() or "Unknown"),
            note=report.error,
        )
    rights = instances.list_rights(session, instance.id)
    runtime = report.status
    player = runtime.player
    control = runtime.control
    if control is None:
        controls = Stat("Controls", "Off")
    elif control.get("camera_error"):
        controls = Stat(
            "Controls", control.get("source_id") or "–", warn=True, title=control["camera_error"]
        )
    else:
        controls = Stat("Controls", control.get("source_id") or "None")
    facts = [
        Stat("Decoding", f"{sum(r.decode for r in rights)} sources"),
        Stat("Viewable", str(sum(r.view for r in rights))),
        controls,
    ]
    badge = Badge("success", "Running")
    if not player.running:
        badge = Badge("danger", "Player stopped")
    elif control and control.get("camera_error"):
        badge = Badge("danger", "Camera error", control["camera_error"])
    return InstanceCard(**base, badge=badge, facts=facts, outputs=_outputs(player, states))


def _outputs(player: PlayerStatus, states: dict[str, SourceStateOut]) -> list[OutputChip]:
    """One chip per output the player reports (older agents: output 1 only)."""
    if not player.running:
        return []
    reported = player.outputs or (
        [PlayerOutput(output=1, shown_source=player.shown_source)] if player.shown_source else []
    )
    chips: list[OutputChip] = []
    for out in reported:
        if out.connected is False:
            kept = f"; {out.selected_source} kept" if out.selected_source else ""
            title = f"no screen found when the player started{kept}"
            chips.append(OutputChip(out.output, "No screen", problem=True, title=title))
            continue
        state = states.get(out.shown_source) if out.shown_source else None
        text = state.label if state else (out.shown_source or "–")
        tally_value = str(state.tally) if state and state.tally in ("pgm", "pvw") else None
        chips.append(OutputChip(out.output, text, tally_value, title=out.screen))
    return chips


def mediamtx_card(instance: Instance, state: MediaMtxState) -> InstanceCard:
    base = {
        "id": instance.id,
        "label": instance.label,
        "module": instance.module,
        "href": f"/media-servers/{instance.id}",
    }
    if not instance.enabled:
        return InstanceCard(**base, badge=Badge("neutral", "Disabled"), note="Disabled: not read.")
    if state.reachable is None:
        badge = Badge("neutral", "Waiting" if state.last_error else "Not read yet")
        return InstanceCard(**base, badge=badge, note=state.last_error or "Not read yet.")
    if not state.reachable:
        return InstanceCard(
            **base, badge=Badge("danger", "Unreachable"), note=state.last_error or "Unreachable."
        )
    facts = [
        Stat("Read by", "Core" if state.read_by == "core" else "Agent"),
        Stat("Paths", str(state.paths)),
        Stat("Version", state.version or "–"),
    ]
    return InstanceCard(**base, badge=Badge("success", "Reachable"), facts=facts)
