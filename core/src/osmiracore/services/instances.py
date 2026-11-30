"""Instances (a module running on a node, ADR 0019) and their rights on sources.

The capacities belong to the node: the decoders and the HDMI outputs used
by all its instances together must fit in it.
"""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Right, Selection
from osmiracore.schemas import InstanceCreate, InstanceOut, InstanceUpdate, RightIn, RightOut
from osmiracore.services import nodes
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.sources import get_source


def to_out(instance: Instance) -> InstanceOut:
    return InstanceOut(
        id=instance.id,
        label=instance.label,
        node_id=instance.node_id,
        module=instance.module,  # type: ignore[arg-type]
        outputs=instance.outputs,
        enabled=instance.enabled,
    )


def right_to_out(right: Right) -> RightOut:
    return RightOut(
        source_id=right.source_id,
        position=right.position,
        decode=right.decode,
        view=right.view,
        control=right.control,
    )


def list_instances(session: Session) -> list[Instance]:
    return list(session.scalars(select(Instance).order_by(Instance.id)))


def get_instance(session: Session, instance_id: str) -> Instance:
    instance = session.get(Instance, instance_id)
    if instance is None:
        raise NotFoundError(f"instance '{instance_id}' not found")
    return instance


def _check_fits(session: Session, data: InstanceUpdate, instance_id: str) -> None:
    """The node exists and has room for the instance's outputs and decoders."""
    node = nodes.get_node(session, data.node_id)
    used = nodes.used_outputs(session, node.id, excluding_instance=instance_id)
    if used + data.outputs > node.outputs:
        raise ConflictError(
            f"node '{node.id}' has {node.outputs} outputs, {used} already used by its "
            f"other instances: {data.outputs} more do not fit"
        )
    current = session.get(Instance, instance_id)
    if current is not None and current.node_id != node.id:
        moving = _count_decode(session, instance_id)
        if nodes.count_decode(session, node.id) + moving > node.max_decoders:
            raise ConflictError(
                f"node '{node.id}' can decode at most {node.max_decoders} sources: "
                f"instance '{instance_id}' decodes {moving}"
            )


def create_instance(session: Session, data: InstanceCreate) -> Instance:
    if session.get(Instance, data.id) is not None:
        raise ConflictError(f"instance '{data.id}' already exists")
    _check_fits(session, data, data.id)
    instance = Instance(
        id=data.id,
        label=data.label,
        node_id=data.node_id,
        module=data.module,
        outputs=data.outputs,
        enabled=data.enabled,
    )
    session.add(instance)
    session.commit()
    return instance


def update_instance(session: Session, instance_id: str, data: InstanceUpdate) -> Instance:
    instance = get_instance(session, instance_id)
    _check_fits(session, data, instance_id)
    instance.label = data.label
    instance.node_id = data.node_id
    instance.module = data.module
    instance.outputs = data.outputs
    instance.enabled = data.enabled
    # Outputs that no longer exist lose their selection.
    session.execute(
        delete(Selection).where(
            Selection.instance_id == instance_id, Selection.output > data.outputs
        )
    )
    session.commit()
    return instance


def delete_instance(session: Session, instance_id: str) -> None:
    """Delete an instance; its rights go with it (ON DELETE CASCADE)."""
    session.delete(get_instance(session, instance_id))
    session.commit()


def list_rights(session: Session, instance_id: str) -> list[Right]:
    get_instance(session, instance_id)
    query = select(Right).where(Right.instance_id == instance_id).order_by(Right.position)
    return list(session.scalars(query))


def set_right(session: Session, instance_id: str, source_id: str, data: RightIn) -> Right:
    """Create or replace the right of an instance on a source."""
    instance = get_instance(session, instance_id)
    get_source(session, source_id)

    taken = session.scalar(
        select(Right.source_id).where(
            Right.instance_id == instance_id,
            Right.position == data.position,
            Right.source_id != source_id,
        )
    )
    if taken is not None:
        raise ConflictError(
            f"position {data.position} on instance '{instance_id}' is already used by '{taken}'"
        )

    if data.decode:
        node = nodes.get_node(session, instance.node_id)
        decoding = nodes.count_decode(session, node.id, excluding=(instance_id, source_id))
        if decoding + 1 > node.max_decoders:
            raise ConflictError(
                f"node '{node.id}' can decode at most {node.max_decoders} sources "
                f"(all its instances together)"
            )

    right = session.get(Right, (instance_id, source_id))
    if right is None:
        right = Right(instance_id=instance_id, source_id=source_id)
        session.add(right)
    right.position = data.position
    right.decode = data.decode
    right.view = data.view
    right.control = data.control
    if not data.view:
        _clear_selections(session, instance_id, source_id)
    session.commit()
    return right


def delete_right(session: Session, instance_id: str, source_id: str) -> None:
    right = session.get(Right, (instance_id, source_id))
    if right is None:
        raise NotFoundError(f"instance '{instance_id}' has no right on source '{source_id}'")
    session.delete(right)
    _clear_selections(session, instance_id, source_id)
    session.commit()


def _clear_selections(session: Session, instance_id: str, source_id: str) -> None:
    """A source the instance may no longer view leaves the instance's outputs."""
    session.execute(
        delete(Selection).where(
            Selection.instance_id == instance_id, Selection.source_id == source_id
        )
    )


def _count_decode(session: Session, instance_id: str, excluding_source: str | None = None) -> int:
    query = select(func.count()).where(Right.instance_id == instance_id, Right.decode)
    if excluding_source is not None:
        query = query.where(Right.source_id != excluding_source)
    return session.scalar(query) or 0
