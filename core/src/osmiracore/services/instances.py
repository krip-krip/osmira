"""Instances (a module running on a node, ADR 0019) and their rights on sources.

The capacities belong to the node: the decoders and the HDMI outputs used
by all its instances together must fit in it. An instance of module mediamtx
(a MediaMTX server) is read by the Core (no node) or by the agent of its node.
"""

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Right, Selection
from osmiracore.schemas import InstanceCreate, InstanceOut, InstanceUpdate, RightIn, RightOut
from osmiracore.services import mediamtx, nodes, sources
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.sources import get_source

# Modules whose instances receive sources (rights, outputs, matrix).
RECEIVING_MODULES = ("osmiracam",)


def to_out(instance: Instance) -> InstanceOut:
    return InstanceOut(
        id=instance.id,
        label=instance.label,
        node_id=instance.node_id,
        module=instance.module,  # type: ignore[arg-type]
        outputs=instance.outputs,
        enabled=instance.enabled,
        settings=public_settings(instance),
    )


def public_settings(instance: Instance) -> dict[str, Any]:
    if instance.module == mediamtx.MODULE:
        return mediamtx.public_settings(instance.settings or {})
    return dict(instance.settings or {})


def right_to_out(right: Right) -> RightOut:
    return RightOut(
        source_id=right.source_id,
        position=right.position,
        decode=right.decode,
        view=right.view,
        control=right.control,
    )


def list_instances(session: Session, receiving_only: bool = False) -> list[Instance]:
    """All instances, or only those that receive sources (no MediaMTX)."""
    query = select(Instance).order_by(Instance.id)
    if receiving_only:
        query = query.where(Instance.module.in_(RECEIVING_MODULES))
    return list(session.scalars(query))


def get_instance(session: Session, instance_id: str) -> Instance:
    instance = session.get(Instance, instance_id)
    if instance is None:
        raise NotFoundError(f"instance '{instance_id}' not found")
    return instance


def _check_fits(
    session: Session, data: InstanceUpdate, instance_id: str, codec_of: nodes.CodecOf
) -> None:
    """The node exists and has room for the instance's outputs and decoders."""
    if data.node_id is None:
        return  # reached by the Core (checked by the schema)
    node = nodes.get_node(session, data.node_id)
    used = nodes.used_outputs(session, node.id, excluding_instance=instance_id)
    outputs = data.outputs or 0
    if used + outputs > node.outputs:
        raise ConflictError(
            f"node '{node.id}' has {node.outputs} outputs, {used} already used by its "
            f"other instances: {outputs} more do not fit"
        )
    current = session.get(Instance, instance_id)
    if current is not None and current.node_id != node.id:
        moving = _count_decode(session, instance_id)
        if nodes.count_decode(session, node.id) + moving > node.max_decoders:
            raise ConflictError(
                f"node '{node.id}' can decode at most {node.max_decoders} sources: "
                f"instance '{instance_id}' decodes {moving}"
            )
        moving_h264 = sum(
            codec_of(s) == nodes.H264
            for s in nodes.decoded_sources(session, node.id, instance_id=instance_id)
        )
        limit = nodes.max_h264(node)
        if nodes.count_decode_h264(session, node.id, codec_of) + moving_h264 > limit:
            raise ConflictError(
                f"node '{node.id}' can decode at most {limit} H.264 sources: "
                f"instance '{instance_id}' decodes {moving_h264}"
            )


def create_instance(
    session: Session, data: InstanceCreate, codec_of: nodes.CodecOf = nodes.declared_codec
) -> Instance:
    if session.get(Instance, data.id) is not None:
        raise ConflictError(f"instance '{data.id}' already exists")
    _check_fits(session, data, data.id, codec_of)
    instance = Instance(
        id=data.id,
        label=data.label,
        node_id=data.node_id,
        module=data.module,
        outputs=data.outputs or 0,
        enabled=data.enabled,
        settings=_settings(data, None),
    )
    session.add(instance)
    session.commit()
    return instance


def update_instance(
    session: Session,
    instance_id: str,
    data: InstanceUpdate,
    codec_of: nodes.CodecOf = nodes.declared_codec,
) -> Instance:
    instance = get_instance(session, instance_id)
    if data.module != instance.module:
        raise ConflictError(
            f"instance '{instance_id}' runs module {instance.module}: a module cannot "
            "change, delete the instance and create a new one"
        )
    _check_fits(session, data, instance_id, codec_of)
    instance.label = data.label
    instance.node_id = data.node_id
    instance.outputs = data.outputs or 0
    instance.enabled = data.enabled
    instance.settings = _settings(data, instance.settings)
    # Sources read from a media server follow a change of its SRT address.
    for source in sources.sources_of_server(session, instance_id):
        sources.refresh_url(source)
    # Outputs that no longer exist lose their selection.
    session.execute(
        delete(Selection).where(
            Selection.instance_id == instance_id, Selection.output > data.outputs
        )
    )
    session.commit()
    return instance


def delete_instance(session: Session, instance_id: str) -> None:
    """Delete an instance; its rights go with it (ON DELETE CASCADE). A media
    server used by sources is kept; its recorded samples stay (history)."""
    instance = get_instance(session, instance_id)
    users = [s.id for s in sources.sources_of_server(session, instance_id)]
    if users:
        raise ConflictError(
            f"media server '{instance_id}' is used by sources {', '.join(users)}: "
            "change their source first"
        )
    session.delete(instance)
    session.commit()


def _settings(data: InstanceUpdate, old: dict[str, Any] | None) -> dict[str, Any]:
    if data.module == mediamtx.MODULE:
        return mediamtx.stored_settings(data.settings, old, data.node_id)
    return dict(data.settings)


def list_rights(session: Session, instance_id: str) -> list[Right]:
    get_instance(session, instance_id)
    query = select(Right).where(Right.instance_id == instance_id).order_by(Right.position)
    return list(session.scalars(query))


def set_right(
    session: Session,
    instance_id: str,
    source_id: str,
    data: RightIn,
    codec_of: nodes.CodecOf = nodes.declared_codec,
) -> Right:
    """Create or replace a right. `codec_of`: known codec of a source, for
    the node's H.264 limit (ADR 0020); the declared codec only by default."""
    """Create or replace the right of an instance on a source."""
    instance = get_instance(session, instance_id)
    source = get_source(session, source_id)
    if instance.module not in RECEIVING_MODULES or instance.node_id is None:
        raise ConflictError(
            f"instance '{instance_id}' (module {instance.module}) receives no sources: no rights"
        )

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
        if codec_of(source) == nodes.H264:
            limit = nodes.max_h264(node)
            h264 = nodes.count_decode_h264(
                session, node.id, codec_of, excluding=(instance_id, source_id)
            )
            if h264 + 1 > limit:
                raise ConflictError(
                    f"node '{node.id}' can decode at most {limit} H.264 sources "
                    f"(all its instances together, ADR 0020)"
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
