"""Catalogs reported by the stations: drivers, input types, gamepad models.

The drivers are agent code, so the stations tell the Core what they can do
(ADR 0015, docs/pilotage.md). The Core keeps the last catalog of each
station, offers the union of the drivers in the source form, checks the
driver options against their description and flags a source whose driver is
unknown to a station allowed to drive it.
"""

import math
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Driver, Right, Source, StationCatalog
from osmiracore.schemas import (
    Catalog,
    CatalogOut,
    DriverInfo,
    KnownDriver,
    StationCatalogOut,
)
from osmiracore.services import stations
from osmiracore.services.errors import InvalidError

# "No PTZ control": never in a catalog, always offered.
NO_DRIVER = "none"


def record(
    session: Session, station_id: str, catalog: Catalog, agent_version: str | None, now: float
) -> None:
    """Keep the catalog a station just sent (the caller commits)."""
    row = session.get(StationCatalog, station_id)
    if row is None:
        row = StationCatalog(station_id=station_id)
        session.add(row)
    row.received_at = now
    row.agent_version = agent_version
    row.payload = catalog.model_dump()


def _to_out(row: StationCatalog) -> StationCatalogOut:
    return StationCatalogOut(
        station_id=row.station_id,
        received_at=datetime.fromtimestamp(row.received_at, UTC).isoformat(timespec="seconds"),
        agent_version=row.agent_version,
        catalog=Catalog.model_validate(row.payload),
    )


def station_catalog(session: Session, station_id: str) -> StationCatalogOut | None:
    stations.get_station(session, station_id)  # 404 for an unknown station
    row = session.get(StationCatalog, station_id)
    return None if row is None else _to_out(row)


def _rows(session: Session) -> list[StationCatalog]:
    return list(session.scalars(select(StationCatalog).order_by(StationCatalog.station_id)))


def known_drivers(session: Session) -> dict[str, KnownDriver]:
    """Drivers reported by at least one station, by name, sorted.

    Two stations may describe a driver differently (agents of different
    versions): the most recent catalog gives the description.
    """
    found: dict[str, KnownDriver] = {}
    for row in sorted(_rows(session), key=lambda r: r.received_at):
        for driver in Catalog.model_validate(row.payload).drivers:
            previous = found.get(driver.name)
            names = previous.stations if previous else []
            found[driver.name] = KnownDriver(
                **driver.model_dump(), stations=sorted({*names, row.station_id})
            )
    return dict(sorted(found.items()))


def full_catalog(session: Session) -> CatalogOut:
    return CatalogOut(
        drivers=list(known_drivers(session).values()),
        stations=[_to_out(row) for row in _rows(session)],
    )


def offered_drivers(session: Session) -> dict[str, KnownDriver]:
    """What the source form offers: the declarative drivers of the Core
    (always there, ADR 0018) and the built-in drivers stations reported."""
    offered = known_drivers(session)
    for row in session.scalars(select(Driver).order_by(Driver.name)):
        offered[row.name] = KnownDriver(name=row.name, label=row.label, declarative=True)
    return dict(sorted(offered.items()))


def driver_warnings(session: Session) -> dict[str, list[str]]:
    """Per source id: stations allowed to drive it that do not know its driver
    (built-in driver missing, or no engine for a declarative one)."""
    catalogs = {row.station_id: Catalog.model_validate(row.payload) for row in _rows(session)}
    reported = {sid: {d.name for d in c.drivers} for sid, c in catalogs.items()}
    declarative = set(session.scalars(select(Driver.name)))
    query = (
        select(Right.station_id, Source.id, Source.control_driver)
        .join(Source, Source.id == Right.source_id)
        .where(Right.control, Source.control_driver != NO_DRIVER)
        .order_by(Source.id, Right.station_id)
    )
    warnings: dict[str, list[str]] = {}
    for station_id, source_id, driver in session.execute(query):
        names = reported.get(station_id)
        if names is None:
            message = f"no catalog from {station_id} yet"
        elif driver in declarative:
            if "http" in catalogs[station_id].engines:
                continue
            message = f"{station_id} cannot run declarative drivers (agent not up to date?)"
        elif driver not in names:
            message = f"driver {driver} unknown on {station_id} (agent not up to date?)"
        else:
            continue
        warnings.setdefault(source_id, []).append(message)
    return warnings


def check_options(session: Session, driver: str, options: dict[str, Any]) -> dict[str, Any]:
    """Options of a source, checked against its driver's description.

    A driver no station reported (yet) is accepted as is: an agent may be
    newer than what the Core has seen. A None value means "driver default"
    and is not stored.
    """
    options = {k: v for k, v in options.items() if v is not None}
    if driver == NO_DRIVER:
        return {}
    if session.get(Driver, driver) is not None:  # declarative: everything is in its definition
        return validate_options(DriverInfo(name=driver), options)
    known = known_drivers(session).get(driver)
    if known is None:
        return options
    return validate_options(known, options)


def validate_options(driver: DriverInfo, options: dict[str, Any]) -> dict[str, Any]:
    specs = {o.name: o for o in driver.options}
    problems: list[str] = []
    for name in options:
        if name not in specs:
            problems.append(f"option {name!r} unknown to driver {driver.name}")
    for name, value in options.items():
        spec = specs.get(name)
        if spec is None:
            continue
        error = _type_error(spec.type, value, spec.choices)
        if error:
            problems.append(f"option {name!r}: {error}")
    if problems:
        raise InvalidError("; ".join(problems))
    return options


def _type_error(kind: str, value: object, choices: list[str]) -> str | None:
    if kind == "int":
        ok = isinstance(value, int) and not isinstance(value, bool)
        return None if ok else "an integer is expected"
    if kind == "float":
        ok = isinstance(value, int | float) and not isinstance(value, bool)
        return None if ok and math.isfinite(float(value)) else "a number is expected"
    if kind == "bool":
        return None if isinstance(value, bool) else "true or false is expected"
    if kind == "choice":
        return None if value in choices else f"one of {', '.join(choices)} is expected"
    if kind == "str":
        return None if isinstance(value, str) else "text is expected"
    return None  # a type this Core does not know yet (newer agent): accepted
