"""Instances (a module running on a node, ADR 0019) and their rights on sources.

The capacities belong to the node: the decoders and the HDMI outputs used
by all its instances together must fit in it. An instance of module mediamtx
(a MediaMTX server) is read by the Core (no node) or by the agent of its node.
"""

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from osmiracore import ids
from osmiracore.models import Instance, Right, Selection
from osmiracore.schemas import InstanceCreate, InstanceOut, InstanceUpdate, RightIn, RightOut
from osmiracore.services import labels, mediamtx, nodes, sources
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
    query = select(Instance).order_by(func.lower(Instance.label))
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
    """The node exists and has room for the instance's outputs."""
    if data.node_id is None:
        return  # reached by the Core (checked by the schema)
    node = nodes.get_node(session, data.node_id)
    used = nodes.used_outputs(session, node.id, excluding_instance=instance_id)
    outputs = data.outputs or 0
    if used + outputs > node.outputs:
        raise ConflictError(
            f"node {labels.named(node)} has {node.outputs} outputs, {used} already used by its "
            f"other instances: {outputs} more do not fit"
        )
    # Decoders are not counted: each instance decodes a window of its sources (ADR 0022).


def create_instance(
    session: Session, data: InstanceCreate, codec_of: nodes.CodecOf = nodes.declared_codec
) -> Instance:
    if data.id is not None and session.get(Instance, data.id) is not None:
        raise ConflictError(f"instance '{data.id}' already exists")
    labels.check_free(session, Instance, data.label, "instance")
    instance_id = data.id or ids.new_id(
        ids.INSTANCE, lambda i: session.get(Instance, i) is not None
    )
    _check_fits(session, data, instance_id, codec_of)
    instance = Instance(
        id=instance_id,
        label=data.label.strip(),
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
            f"instance {labels.named(instance)} runs module {instance.module}: a module cannot "
            "change, delete the instance and create a new one"
        )
    labels.check_free(session, Instance, data.label, "instance", instance_id)
    _check_fits(session, data, instance_id, codec_of)
    if data.node_id is None and instance.node_id is not None:
        pulled = sources.pulled_paths(session, instance_id)
        if pulled:
            users = sorted({s for p in pulled for s in p.sources})
            raise ConflictError(
                f"media server {labels.named(instance)} has pulled sources ({', '.join(users)}): "
                "only the agent of its machine keeps them, it cannot be read directly"
            )
    instance.label = data.label.strip()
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
    users = [labels.named(s) for s in sources.sources_of_server(session, instance_id)]
    if users:
        raise ConflictError(
            f"media server {labels.named(instance)} is used by sources {', '.join(users)}: "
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
    """Create or replace the right of an instance on a source. Decoders are
    not counted (ADR 0022); `codec_of` is kept for the callers."""
    instance = get_instance(session, instance_id)
    get_source(session, source_id)  # 404 if missing
    if instance.module not in RECEIVING_MODULES or instance.node_id is None:
        raise ConflictError(
            f"instance {labels.named(instance)} (module {instance.module}) receives no sources: "
            "no rights"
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
            f"position {data.position} on instance {labels.named(instance)} is already used "
            f"by {labels.named(get_source(session, taken))}"
        )

    # No decoder count: the instance decodes a window of its sources (ADR 0022).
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
