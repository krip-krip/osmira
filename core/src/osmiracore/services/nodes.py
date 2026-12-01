"""Nodes: the machines of the system (ADR 0019). Their capacities (decoders,
H.264 decoders, HDMI outputs) are shared by the instances they run."""

from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Node, NodeLimits, Right, Source
from osmiracore.schemas import NodeCreate, NodeOut, NodeUpdate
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
    return list(session.scalars(select(Node).order_by(Node.id)))


def get_node(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise NotFoundError(f"node '{node_id}' not found")
    return node


def create_node(session: Session, data: NodeCreate) -> Node:
    if session.get(Node, data.id) is not None:
        raise ConflictError(f"node '{data.id}' already exists")
    node = Node(id=data.id, label=data.label, max_decoders=data.max_decoders, outputs=data.outputs)
    node.limits = NodeLimits(max_h264_decoders=data.max_h264_decoders)
    session.add(node)
    session.commit()
    return node


def update_node(
    session: Session, node_id: str, data: NodeUpdate, codec_of: CodecOf = declared_codec
) -> Node:
    node = get_node(session, node_id)
    decoding = count_decode(session, node_id)
    if data.max_decoders < decoding:
        raise ConflictError(
            f"node '{node_id}' decodes {decoding} sources: "
            f"remove decode rights before lowering max_decoders to {data.max_decoders}"
        )
    h264 = count_decode_h264(session, node_id, codec_of)
    if data.max_h264_decoders < h264:
        raise ConflictError(
            f"node '{node_id}' decodes {h264} H.264 sources: remove decode rights "
            f"before lowering max_h264_decoders to {data.max_h264_decoders}"
        )
    used = used_outputs(session, node_id)
    if data.outputs < used:
        raise ConflictError(
            f"the instances of node '{node_id}' use {used} outputs: "
            f"change them before lowering outputs to {data.outputs}"
        )
    node.label = data.label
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
    names = list(session.scalars(select(Instance.id).where(Instance.node_id == node_id)))
    if names:
        raise ConflictError(f"node '{node_id}' runs {', '.join(names)}: move or delete them first")
    session.delete(node)
    session.commit()


def node_instances(session: Session, node_id: str, enabled_only: bool = False) -> list[Instance]:
    query = select(Instance).where(Instance.node_id == node_id).order_by(Instance.id)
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
