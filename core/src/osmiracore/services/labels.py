"""Labels are the names people use (ADR 0023): unique per type of object."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.db import Base
from osmiracore.services.errors import ConflictError


def named(obj: object) -> str:
    """How messages name an object: its label, then its id (“Cadreur 1” (ins-35vy69))."""
    return f"“{obj.label}” ({obj.id})"  # type: ignore[attr-defined]


def check_free(
    session: Session, model: type[Base], label: str, kind: str, own_id: str | None = None
) -> None:
    """Refuse a label already used by another object of the same type (case and
    surrounding spaces ignored: "Cam 1" and "cam 1 " would be confused)."""
    wanted = label.strip().casefold()
    rows = session.execute(select(model.id, model.label)).all()  # type: ignore[attr-defined]
    for other_id, other_label in rows:
        if other_id != own_id and other_label.strip().casefold() == wanted:
            raise ConflictError(f"label '{label.strip()}' is already used by another {kind}")
