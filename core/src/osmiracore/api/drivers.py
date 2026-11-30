"""/api/drivers: declarative camera drivers written in the Core (ADR 0018).

The body of POST and PUT is the definition itself (docs/drivers/declarative.md).
"""

from typing import Any

from fastapi import APIRouter, Body, status

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.schemas import DriverOut
from osmiracore.services import drivers

router = APIRouter(prefix="/api/drivers", tags=["drivers"])

Definition = Body(description="Driver definition (JSON), see docs/drivers/declarative.md")


@router.get("")
def list_drivers(session: SessionDep) -> list[DriverOut]:
    return [drivers.to_out(session, d) for d in drivers.list_drivers(session)]


@router.get("/examples")
def examples() -> dict[str, dict[str, Any]]:
    """Example definitions shipped with the Core, to copy."""
    return drivers.examples()


@router.post("", status_code=status.HTTP_201_CREATED)
def create_driver(session: SessionDep, definition: dict[str, Any] = Definition) -> DriverOut:
    return drivers.to_out(session, drivers.create_driver(session, definition))


@router.get("/{name}")
def get_driver(name: str, session: SessionDep) -> DriverOut:
    return drivers.to_out(session, drivers.get_driver(session, name))


@router.put("/{name}")
def update_driver(
    name: str, session: SessionDep, bus: BusDep, definition: dict[str, Any] = Definition
) -> DriverOut:
    """Instances whose sources use this driver get a new configuration."""
    driver = drivers.update_driver(session, name, definition)
    bus.sync(session)
    return drivers.to_out(session, driver)


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_driver(name: str, session: SessionDep) -> None:
    """Refused (409) while a source uses it."""
    drivers.delete_driver(session, name)
