"""Camera drivers of the release (ADR 0024), with the sources that use them.

Read only: a driver is added by a new release (osmira_drivers and its code
in the module), never in the Core.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Source
from osmiracore.schemas import DriverOut
from osmiracore.services import catalog
from osmiracore.services.errors import NotFoundError


def list_drivers(session: Session) -> list[DriverOut]:
    used: dict[str, list[str]] = {}
    for source_id, driver in session.execute(
        select(Source.id, Source.control_driver).order_by(Source.id)
    ):
        used.setdefault(driver, []).append(source_id)
    return [
        DriverOut(**driver.model_dump(), sources=used.get(name, []))
        for name, driver in catalog.offered_drivers(session).items()
    ]


def get_driver(session: Session, name: str) -> DriverOut:
    found = next((d for d in list_drivers(session) if d.name == name), None)
    if found is None:
        raise NotFoundError(f"driver '{name}' is not in this release")
    return found
