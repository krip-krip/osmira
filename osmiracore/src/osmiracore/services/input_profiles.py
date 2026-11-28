"""Gamepad profile library and the gamepad settings of each station (ADR 0016)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import InputProfile, StationControl
from osmiracore.schemas import (
    InputProfileCreate,
    InputProfileOut,
    InputProfileUpdate,
    ProfileData,
    StationControlIn,
    StationControlOut,
)
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.stations import get_station


def to_out(session: Session, profile: InputProfile) -> InputProfileOut:
    users = session.scalars(
        select(StationControl.station_id)
        .where(StationControl.profile_id == profile.id)
        .order_by(StationControl.station_id)
    )
    return InputProfileOut(
        id=profile.id,
        label=profile.label,
        gamepad=profile.gamepad,
        data=ProfileData.model_validate(profile.data),
        stations=list(users),
    )


def list_profiles(session: Session) -> list[InputProfile]:
    return list(session.scalars(select(InputProfile).order_by(InputProfile.id)))


def get_profile(session: Session, profile_id: str) -> InputProfile:
    profile = session.get(InputProfile, profile_id)
    if profile is None:
        raise NotFoundError(f"input profile '{profile_id}' not found")
    return profile


def create_profile(session: Session, data: InputProfileCreate) -> InputProfile:
    if session.get(InputProfile, data.id) is not None:
        raise ConflictError(f"input profile '{data.id}' already exists")
    profile = InputProfile(
        id=data.id, label=data.label, gamepad=data.gamepad, data=data.data.model_dump()
    )
    session.add(profile)
    session.commit()
    return profile


def update_profile(session: Session, profile_id: str, data: InputProfileUpdate) -> InputProfile:
    profile = get_profile(session, profile_id)
    profile.label = data.label
    profile.gamepad = data.gamepad
    profile.data = data.data.model_dump()
    session.commit()
    return profile


def delete_profile(session: Session, profile_id: str) -> None:
    """Stations using it go back to the agent's built-in profile (ON DELETE SET NULL)."""
    session.delete(get_profile(session, profile_id))
    session.commit()


# --- gamepad settings of a station ----------------------------------------------


def get_station_control(session: Session, station_id: str) -> StationControlOut:
    station = get_station(session, station_id)
    row = session.get(StationControl, station_id)
    if row is None:
        return StationControlOut()
    # A station with fewer outputs than before follows its last output.
    return StationControlOut(profile_id=row.profile_id, output=min(row.output, station.outputs))


def set_station_control(
    session: Session, station_id: str, data: StationControlIn
) -> StationControlOut:
    station = get_station(session, station_id)
    if data.output > station.outputs:
        raise ConflictError(
            f"station '{station_id}' has {station.outputs} output(s), not {data.output}"
        )
    if data.profile_id is not None:
        get_profile(session, data.profile_id)
    row = session.get(StationControl, station_id)
    if row is None:
        row = StationControl(station_id=station_id)
        session.add(row)
    row.profile_id = data.profile_id
    row.output = data.output
    session.commit()
    return StationControlOut(profile_id=row.profile_id, output=row.output)
