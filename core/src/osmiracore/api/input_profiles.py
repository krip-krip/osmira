"""/api/input-profiles: the gamepad profile library (ADR 0016)."""

from typing import Any

from fastapi import APIRouter, status

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.gamepads import models
from osmiracore.schemas import InputProfileCreate, InputProfileOut, InputProfileUpdate
from osmiracore.services import input_profiles

router = APIRouter(prefix="/api/input-profiles", tags=["input profiles"])


@router.get("")
def list_profiles(session: SessionDep) -> list[InputProfileOut]:
    return [input_profiles.to_out(session, p) for p in input_profiles.list_profiles(session)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_profile(data: InputProfileCreate, session: SessionDep, bus: BusDep) -> InputProfileOut:
    profile = input_profiles.create_profile(session, data)
    bus.sync(session)
    return input_profiles.to_out(session, profile)


@router.get("/gamepads")
def list_gamepads() -> list[dict[str, Any]]:
    """Gamepad models a profile can be made for, with their default profile."""
    return [
        {
            "id": m.id,
            "label": m.label,
            "usb_ids": list(m.usb_ids),
            "controls": [
                {"id": c.id, "code": c.code, "label": c.label, "kind": c.kind} for c in m.controls
            ],
            "default_profile": m.default_profile,
        }
        for m in models().values()
    ]


@router.get("/{profile_id}")
def get_profile(profile_id: str, session: SessionDep) -> InputProfileOut:
    return input_profiles.to_out(session, input_profiles.get_profile(session, profile_id))


@router.put("/{profile_id}")
def update_profile(
    profile_id: str, data: InputProfileUpdate, session: SessionDep, bus: BusDep
) -> InputProfileOut:
    """Instances using this profile get it at once (config_changed)."""
    profile = input_profiles.update_profile(session, profile_id, data)
    bus.sync(session)
    return input_profiles.to_out(session, profile)


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: str, session: SessionDep, bus: BusDep) -> None:
    """Instances using it go back to the agent's built-in profile."""
    input_profiles.delete_profile(session, profile_id)
    bus.sync(session)
