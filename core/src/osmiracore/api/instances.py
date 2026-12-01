"""/api/instances routes: instances (a module running on a node, ADR 0019),
their rights on sources, gamepad settings and the matrix selection."""

from fastapi import APIRouter, status

from osmiracore.api.deps import BusDep, CodecsDep, SessionDep
from osmiracore.schemas import (
    InstanceControlIn,
    InstanceControlOut,
    InstanceCreate,
    InstanceOut,
    InstanceUpdate,
    OutputSelection,
    RightIn,
    RightOut,
    SelectionIn,
)
from osmiracore.services import input_profiles, instances, selection

router = APIRouter(prefix="/api/instances", tags=["instances"])


@router.get("")
def list_instances(session: SessionDep) -> list[InstanceOut]:
    return [instances.to_out(s) for s in instances.list_instances(session)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_instance(
    data: InstanceCreate, session: SessionDep, bus: BusDep, codec_of: CodecsDep
) -> InstanceOut:
    instance = instances.create_instance(session, data, codec_of)
    bus.sync(session)
    return instances.to_out(instance)


@router.get("/{instance_id}")
def get_instance(instance_id: str, session: SessionDep) -> InstanceOut:
    return instances.to_out(instances.get_instance(session, instance_id))


@router.put("/{instance_id}")
def update_instance(
    instance_id: str, data: InstanceUpdate, session: SessionDep, bus: BusDep, codec_of: CodecsDep
) -> InstanceOut:
    instance = instances.update_instance(session, instance_id, data, codec_of)
    bus.sync(session)
    return instances.to_out(instance)


@router.delete("/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_instance(instance_id: str, session: SessionDep, bus: BusDep) -> None:
    instances.delete_instance(session, instance_id)
    bus.sync(session)


# --- rights -------------------------------------------------------------------


@router.get("/{instance_id}/rights")
def list_rights(instance_id: str, session: SessionDep) -> list[RightOut]:
    return [instances.right_to_out(r) for r in instances.list_rights(session, instance_id)]


@router.put("/{instance_id}/rights/{source_id}")
def set_right(
    instance_id: str,
    source_id: str,
    data: RightIn,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
) -> RightOut:
    right = instances.set_right(session, instance_id, source_id, data, codec_of)
    bus.sync(session)
    return instances.right_to_out(right)


@router.delete("/{instance_id}/rights/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_right(instance_id: str, source_id: str, session: SessionDep, bus: BusDep) -> None:
    instances.delete_right(session, instance_id, source_id)
    bus.sync(session)


# --- gamepad settings -----------------------------------------------------------


@router.get("/{instance_id}/control")
def get_control(instance_id: str, session: SessionDep) -> InstanceControlOut:
    """Gamepad profile of the instance (None: built-in) and the output it follows."""
    return input_profiles.get_instance_control(session, instance_id)


@router.put("/{instance_id}/control")
def set_control(
    instance_id: str, data: InstanceControlIn, session: SessionDep, bus: BusDep
) -> InstanceControlOut:
    result = input_profiles.set_instance_control(session, instance_id, data)
    bus.sync(session)
    return result


# --- selection (matrix) -------------------------------------------------------


@router.get("/{instance_id}/outputs")
def list_outputs(instance_id: str, session: SessionDep) -> list[OutputSelection]:
    instance = instances.get_instance(session, instance_id)
    return selection.output_selections(session, instance)


@router.put("/{instance_id}/outputs/{output}/selection")
def set_selection(
    instance_id: str, output: int, data: SelectionIn, session: SessionDep, bus: BusDep
) -> OutputSelection:
    """Show a source on an instance output. The instance needs the 'view' right on it."""
    selection.set_selection(session, instance_id, output, data.source_id)
    bus.sync(session)
    return OutputSelection(output=output, source_id=data.source_id)
