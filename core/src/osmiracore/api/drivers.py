"""/api/drivers: the camera drivers of the release (ADR 0024), read only."""

from fastapi import APIRouter

from osmiracore.api.deps import SessionDep
from osmiracore.schemas import DriverOut
from osmiracore.services import drivers

router = APIRouter(prefix="/api/drivers", tags=["drivers"])


@router.get("")
def list_drivers(session: SessionDep) -> list[DriverOut]:
    """Every camera driver of the release, the nodes that reported it and the
    sources that use it."""
    return drivers.list_drivers(session)


@router.get("/{name}")
def get_driver(name: str, session: SessionDep) -> DriverOut:
    return drivers.get_driver(session, name)
