"""Nodes: the machines of the system (ADR 0019). Their capacities (decoders,
H.264 decoders, HDMI outputs) are shared by the instances they run."""

import time
from collections.abc import Callable

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from osmiracore import hardware, ids
from osmiracore.models import Instance, Node, NodeLimits, RefusedAgent, Right, Source
from osmiracore.schemas import NodeAnnounce, NodeCreate, NodeOut, NodeUpdate
from osmiracore.services import labels
from osmiracore.services.errors import ConflictError, NotFoundError

# Known codec of a source ("hevc", "h264", None: not known); built per request
# by services.codecs.lookup() (declared, media server, instances).
CodecOf = Callable[[Source], str | None]

H264 = "h264"
# One H.264 1080p50 next to three HEVC on a Pi 4 (ADR 0020).
DEFAULT_MAX_H264 = 1


def declared_codec(source: Source) -> str | None:
    """The codec declared on the source only (when nothing else is at hand)."""
    return source.media_codec


def max_h264(node: Node) -> int:
    return node.limits.max_h264_decoders if node.limits is not None else DEFAULT_MAX_H264


def to_out(node: Node) -> NodeOut:
    return NodeOut(
        id=node.id,
        label=node.label,
        max_decoders=node.max_decoders,
        max_h264_decoders=max_h264(node),
        outputs=node.outputs,
    )


def list_nodes(session: Session) -> list[Node]:
    return list(session.scalars(select(Node).order_by(func.lower(Node.label))))


def get_node(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise NotFoundError(f"node '{node_id}' not found")
    return node


def create_node(session: Session, data: NodeCreate) -> Node:
    if data.id is not None and session.get(Node, data.id) is not None:
        raise ConflictError(f"node '{data.id}' already exists")
    labels.check_free(session, Node, data.label, "node")
    node_id = data.id or ids.new_id(ids.NODE, lambda i: session.get(Node, i) is not None)
    node = Node(
        id=node_id,
        label=data.label.strip(),
        max_decoders=data.max_decoders,
        outputs=data.outputs,
    )
    node.limits = NodeLimits(max_h264_decoders=data.max_h264_decoders)
    session.add(node)
    session.commit()
    return node


def announce(session: Session, node_id: str, data: NodeAnnounce) -> tuple[Node, bool]:
    """An agent tells who it is (ADR 0023). Unknown: it becomes a node at once,
    its capacities prefilled from its hardware model. Known: its label follows
    the agent's settings. A label used by another node is refused (409) and
    the agent is listed as refused until that is fixed. True if created."""
    node = session.get(Node, node_id)
    try:
        labels.check_free(session, Node, data.label, "node", node_id)
    except ConflictError as exc:
        refused = session.get(RefusedAgent, node_id) or RefusedAgent(node_id=node_id)
        refused.label = data.label.strip()
        refused.hostname = data.hostname
        refused.reason = str(exc)
        refused.last_seen = time.time()
        session.merge(refused)
        session.commit()
        raise
    session.execute(delete(RefusedAgent).where(RefusedAgent.node_id == node_id))
    if node is not None:
        node.label = data.label.strip()
        session.commit()
        return node, False
    model = data.hardware.get("model")
    capacities = hardware.capacities(model if isinstance(model, str) else None)
    node = Node(
        id=node_id,
        label=data.label.strip(),
        max_decoders=capacities.max_decoders,
        outputs=capacities.outputs,
    )
    node.limits = NodeLimits(max_h264_decoders=capacities.max_h264_decoders)
    session.add(node)
    session.commit()
    return node, True


def refused_agents(session: Session, since: float) -> list[RefusedAgent]:
    """Agents refused and still trying (seen after `since`), for the Nodes page."""
    query = select(RefusedAgent).where(RefusedAgent.last_seen >= since)
    return list(session.scalars(query.order_by(func.lower(RefusedAgent.label))))


def update_node(
    session: Session, node_id: str, data: NodeUpdate, codec_of: CodecOf = declared_codec
) -> Node:
    node = get_node(session, node_id)
    used = used_outputs(session, node_id)
    if data.outputs < used:
        raise ConflictError(
            f"the instances of node {labels.named(node)} use {used} outputs: "
            f"change them before lowering outputs to {data.outputs}"
        )
    if data.label is not None:
        labels.check_free(session, Node, data.label, "node", node_id)
        node.label = data.label.strip()
    node.max_decoders = data.max_decoders
    node.outputs = data.outputs
    if node.limits is None:
        node.limits = NodeLimits(max_h264_decoders=data.max_h264_decoders)
    else:
        node.limits.max_h264_decoders = data.max_h264_decoders
    session.commit()
    return node


def delete_node(session: Session, node_id: str) -> None:
    node = get_node(session, node_id)
    names = list(session.scalars(select(Instance.label).where(Instance.node_id == node_id)))
    if names:
        raise ConflictError(
            f"node {labels.named(node)} runs {', '.join(names)}: move or delete them first"
        )
    session.delete(node)
    session.commit()


def node_instances(session: Session, node_id: str, enabled_only: bool = False) -> list[Instance]:
    query = select(Instance).where(Instance.node_id == node_id).order_by(func.lower(Instance.label))
    if enabled_only:
        query = query.where(Instance.enabled)
    return list(session.scalars(query))


def count_decode(
    session: Session,
    node_id: str,
    excluding: tuple[str, str] | None = None,
) -> int:
    """Sources decoded on a node, all its instances together. `excluding`:
    (instance id, source id) of a right about to change."""
    query = (
        select(func.count())
        .select_from(Right)
        .join(Instance, Instance.id == Right.instance_id)
        .where(Instance.node_id == node_id, Right.decode)
    )
    if excluding is not None:
        instance_id, source_id = excluding
        query = query.where((Right.instance_id != instance_id) | (Right.source_id != source_id))
    return session.scalar(query) or 0


def decoded_sources(
    session: Session,
    node_id: str,
    excluding: tuple[str, str] | None = None,
    instance_id: str | None = None,
) -> list[Source]:
    """Sources decoded on a node (once per decode right), or by one of its
    instances. `excluding`: (instance id, source id) of a right about to change."""
    query = (
        select(Source)
        .join(Right, Right.source_id == Source.id)
        .join(Instance, Instance.id == Right.instance_id)
        .where(Right.decode)
    )
    if instance_id is not None:
        query = query.where(Instance.id == instance_id)
    else:
        query = query.where(Instance.node_id == node_id)
    if excluding is not None:
        right_instance, right_source = excluding
        query = query.where(
            (Right.instance_id != right_instance) | (Right.source_id != right_source)
        )
    return list(session.scalars(query))


def count_decode_h264(
    session: Session,
    node_id: str,
    codec_of: CodecOf,
    excluding: tuple[str, str] | None = None,
) -> int:
    """H.264 sources decoded on a node, all its instances together (ADR 0020).
    Only sources whose codec is known count."""
    return sum(codec_of(s) == H264 for s in decoded_sources(session, node_id, excluding))


def used_outputs(session: Session, node_id: str, excluding_instance: str | None = None) -> int:
    """Outputs used by the instances of a node."""
    query = select(func.coalesce(func.sum(Instance.outputs), 0)).where(Instance.node_id == node_id)
    if excluding_instance is not None:
        query = query.where(Instance.id != excluding_instance)
    return session.scalar(query) or 0
