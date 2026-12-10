"""Gamepad profile library and the gamepad settings of each instance (ADR 0016)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore import ids
from osmiracore.models import InputProfile, InstanceControl
from osmiracore.schemas import (
    InputProfileCreate,
    InputProfileOut,
    InputProfileUpdate,
    InstanceControlIn,
    InstanceControlOut,
    ProfileData,
)
from osmiracore.services import labels
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.instances import get_instance


def to_out(session: Session, profile: InputProfile) -> InputProfileOut:
    users = session.scalars(
        select(InstanceControl.instance_id)
        .where(InstanceControl.profile_id == profile.id)
        .order_by(InstanceControl.instance_id)
    )
    return InputProfileOut(
        id=profile.id,
        label=profile.label,
        gamepad=profile.gamepad,
        data=ProfileData.model_validate(profile.data),
        instances=list(users),
    )


def list_profiles(session: Session) -> list[InputProfile]:
    return list(session.scalars(select(InputProfile).order_by(func.lower(InputProfile.label))))


def get_profile(session: Session, profile_id: str) -> InputProfile:
    profile = session.get(InputProfile, profile_id)
    if profile is None:
        raise NotFoundError(f"input profile '{profile_id}' not found")
    return profile


def create_profile(session: Session, data: InputProfileCreate) -> InputProfile:
    if data.id is not None and session.get(InputProfile, data.id) is not None:
        raise ConflictError(f"input profile '{data.id}' already exists")
    labels.check_free(session, InputProfile, data.label, "input profile")
    profile_id = data.id or ids.new_id(
        ids.PROFILE, lambda i: session.get(InputProfile, i) is not None
    )
    profile = InputProfile(
        id=profile_id, label=data.label, gamepad=data.gamepad, data=data.data.model_dump()
    )
    session.add(profile)
    session.commit()
    return profile


def update_profile(session: Session, profile_id: str, data: InputProfileUpdate) -> InputProfile:
    profile = get_profile(session, profile_id)
    labels.check_free(session, InputProfile, data.label, "input profile", profile_id)
    profile.label = data.label
    profile.gamepad = data.gamepad
    profile.data = data.data.model_dump()
    session.commit()
    return profile


def delete_profile(session: Session, profile_id: str) -> None:
    """Instances using it go back to the agent's built-in profile (ON DELETE SET NULL)."""
    session.delete(get_profile(session, profile_id))
    session.commit()


# --- gamepad settings of an instance ----------------------------------------------


def get_instance_control(session: Session, instance_id: str) -> InstanceControlOut:
    instance = get_instance(session, instance_id)
    row = session.get(InstanceControl, instance_id)
    if row is None:
        return InstanceControlOut()
    # An instance with fewer outputs than before follows its last output.
    return InstanceControlOut(profile_id=row.profile_id, output=min(row.output, instance.outputs))


def set_instance_control(
    session: Session, instance_id: str, data: InstanceControlIn
) -> InstanceControlOut:
    instance = get_instance(session, instance_id)
    if data.output > instance.outputs:
        raise ConflictError(
            f"instance {labels.named(instance)} has {instance.outputs} output(s), not {data.output}"
        )
    if data.profile_id is not None:
        get_profile(session, data.profile_id)
    row = session.get(InstanceControl, instance_id)
    if row is None:
        row = InstanceControl(instance_id=instance_id)
        session.add(row)
    row.profile_id = data.profile_id
    row.output = data.output
    session.commit()
    return InstanceControlOut(profile_id=row.profile_id, output=row.output)
