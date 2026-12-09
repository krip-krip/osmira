"""Declarative camera drivers written in the Core (ADR 0018).

A definition is checked with driver_format, an exact copy of OsmiraCam's
modules/osmiracam/src/osmiracam/control/drivers/definition.py (a test keeps
them equal), so the Core refuses what an instance would refuse. It is sent to the instances in
the control block of the sources that use it.
"""

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore import driver_format
from osmiracore.models import Driver, Node, Source
from osmiracore.schemas import DriverOut
from osmiracore.services import catalog, labels
from osmiracore.services.errors import ConflictError, InvalidError, NotFoundError

EXAMPLES_DIR = Path(__file__).parent.parent / "driver_examples"


def examples() -> dict[str, dict[str, Any]]:
    """Example definitions shipped with the Core, by file name (without .json)."""
    return {p.stem: json.loads(p.read_text()) for p in sorted(EXAMPLES_DIR.glob("*.json"))}


def check(definition: object) -> driver_format.Definition:
    try:
        return driver_format.parse(definition)
    except driver_format.DefinitionError as exc:
        raise InvalidError(str(exc)) from None


def capabilities(parsed: driver_format.Definition) -> dict[str, Any]:
    return {
        "pan_tilt": True,
        "zoom": "zoom" in parsed.commands,
        "focus": "focus" in parsed.commands,
        "autofocus": "autofocus" in parsed.commands,
        "presets": parsed.presets,
    }


def to_out(session: Session, driver: Driver) -> DriverOut:
    used = session.scalars(
        select(Source.id).where(Source.control_driver == driver.name).order_by(Source.id)
    )
    return DriverOut(
        name=driver.name,
        label=driver.label,
        definition=driver.definition,
        capabilities=capabilities(check(driver.definition)),
        sources=list(used),
    )


def list_drivers(session: Session) -> list[Driver]:
    return list(session.scalars(select(Driver).order_by(Driver.name)))


def get_driver(session: Session, name: str) -> Driver:
    driver = session.get(Driver, name)
    if driver is None:
        raise NotFoundError(f"driver '{name}' not found")
    return driver


def find(session: Session, name: str) -> Driver | None:
    return session.get(Driver, name)


def create_driver(session: Session, definition: object) -> Driver:
    parsed = check(definition)
    if parsed.name == catalog.NO_DRIVER:
        raise ConflictError("'none' means no PTZ control: choose another name")
    if session.get(Driver, parsed.name) is not None:
        raise ConflictError(f"driver '{parsed.name}' already exists")
    reported = catalog.known_drivers(session)
    if parsed.name in reported:
        names = ", ".join(
            labels.named(node)
            for node in (session.get(Node, n) for n in reported[parsed.name].nodes)
            if node is not None
        )
        raise ConflictError(
            f"'{parsed.name}' is a driver built into a module (nodes {names}): choose another name"
        )
    driver = Driver(name=parsed.name, label=parsed.label, definition=dict(parsed.raw))
    session.add(driver)
    session.commit()
    return driver


def update_driver(session: Session, name: str, definition: object) -> Driver:
    driver = get_driver(session, name)
    parsed = check(definition)
    if parsed.name != name:
        raise InvalidError(f"name: the name cannot change ('{name}'); create a new driver instead")
    driver.label = parsed.label
    driver.definition = dict(parsed.raw)
    session.commit()
    return driver


def delete_driver(session: Session, name: str) -> None:
    driver = get_driver(session, name)
    users = session.scalars(select(Source).where(Source.control_driver == name))
    names = sorted(labels.named(s) for s in users)
    if names:
        raise ConflictError(
            f"driver “{driver.label}” ({name}) is used by {', '.join(names)}: "
            "change their driver first"
        )
    session.delete(driver)
    session.commit()
