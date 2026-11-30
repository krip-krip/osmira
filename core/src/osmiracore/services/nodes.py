"""Nodes: the machines of the system (ADR 0019). Their capacities (decoders,
HDMI outputs) are shared by the instances they run."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Node, Right
from osmiracore.schemas import NodeCreate, NodeOut, NodeUpdate
from osmiracore.services.errors import ConflictError, NotFoundError


def to_out(node: Node) -> NodeOut:
    return NodeOut(
        id=node.id, label=node.label, max_decoders=node.max_decoders, outputs=node.outputs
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
    session.add(node)
    session.commit()
    return node


def update_node(session: Session, node_id: str, data: NodeUpdate) -> Node:
    node = get_node(session, node_id)
    decoding = count_decode(session, node_id)
    if data.max_decoders < decoding:
        raise ConflictError(
            f"node '{node_id}' decodes {decoding} sources: "
            f"remove decode rights before lowering max_decoders to {data.max_decoders}"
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


def used_outputs(session: Session, node_id: str, excluding_instance: str | None = None) -> int:
    """Outputs used by the instances of a node."""
    query = select(func.coalesce(func.sum(Instance.outputs), 0)).where(Instance.node_id == node_id)
    if excluding_instance is not None:
        query = query.where(Instance.id != excluding_instance)
    return session.scalar(query) or 0
