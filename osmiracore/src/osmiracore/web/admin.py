"""Pages to manage sources, stations and station rights."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from osmiracore.api.deps import BusDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.models import Right
from osmiracore.schemas import DriverInfo
from osmiracore.services import catalog, input_profiles, media_servers, sources, stations
from osmiracore.services import status as heartbeat
from osmiracore.services.errors import ConflictError, InvalidError, NotFoundError
from osmiracore.web.forms import FormError, RightForm, SourceForm, StationForm, preview_source
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)

FormErrors = (FormError, ConflictError, InvalidError, NotFoundError)


def _messages(exc: Exception) -> list[str]:
    return exc.messages if isinstance(exc, FormError) else [str(exc)]


def _done(url: str) -> RedirectResponse:
    # 303: the browser follows with a GET (no "resend the form?" on reload).
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


# --- sources ------------------------------------------------------------------


@router.get("/sources")
def source_list(
    request: Request, session: SessionDep, settings: SettingsDep, collector: CollectorDep
) -> HTMLResponse:
    received = heartbeat.received_media(session, settings.online_timeout_s)
    views = [
        sources.to_out(c, received.get(c.id), collector.server_stream(c))
        for c in sources.list_sources(session)
    ]
    return TEMPLATES.TemplateResponse(
        request,
        "sources.html",
        {
            "active": "sources",
            "sources": views,
            "drivers": catalog.offered_drivers(session),
            "driver_warnings": catalog.driver_warnings(session),
        },
    )


@router.get("/sources/new")
def source_new(
    request: Request,
    session: SessionDep,
    via: str | None = None,
    media_server_id: str = "",
    path: str = "",
    id: str = "",  # noqa: A002  (form field name)
    label: str = "",
) -> HTMLResponse:
    """Empty form, or prefilled from a media exposed by a media server."""
    form = SourceForm(id=id, label=label, media_server_id=media_server_id, path=path)
    if via in ("media_server", "direct"):
        form.via = via
    return _source_form(request, session, form, is_new=True)


@router.post("/sources/via")
def source_via(
    request: Request, session: SessionDep, form: Annotated[SourceForm, Form()]
) -> HTMLResponse:
    """The Via block alone, redrawn while the user changes it (htmx)."""
    return TEMPLATES.TemplateResponse(
        request, "_source_via.html", {"form": form, **_via_context(session, form)}
    )


@router.post("/sources/driver-options")
def source_driver_options(
    request: Request, session: SessionDep, form: Annotated[SourceForm, Form()]
) -> HTMLResponse:
    """The driver options alone, redrawn when another driver is chosen (htmx)."""
    return TEMPLATES.TemplateResponse(
        request, "_driver_options.html", {"form": form, **_control_context(session, form)}
    )


@router.post("/sources/new")
def source_create(
    request: Request, session: SessionDep, bus: BusDep, form: Annotated[SourceForm, Form()]
) -> Response:
    try:
        sources.create_source(session, form.to_create(_driver(session, form)))
    except FormErrors as exc:
        session.rollback()
        return _source_form(request, session, form, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done("/sources")


@router.get("/sources/{source_id}")
def source_edit(request: Request, session: SessionDep, source_id: str) -> HTMLResponse:
    source = sources.get_source(session, source_id)
    form = SourceForm.from_source(source)
    return _source_form(
        request, session, form, is_new=False, password_set=bool(source.control_password)
    )


@router.post("/sources/{source_id}")
def source_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    source_id: str,
    form: Annotated[SourceForm, Form()],
) -> Response:
    form.id = source_id  # the identifier cannot change
    try:
        sources.update_source(session, source_id, form.to_update(_driver(session, form)))
    except FormErrors as exc:
        session.rollback()
        source = sources.get_source(session, source_id)
        return _source_form(
            request,
            session,
            form,
            is_new=False,
            password_set=bool(source.control_password),
            errors=_messages(exc),
        )
    bus.sync(session)
    return _done("/sources")


@router.post("/sources/{source_id}/delete")
def source_delete(session: SessionDep, bus: BusDep, source_id: str) -> RedirectResponse:
    sources.delete_source(session, source_id)
    bus.sync(session)
    return _done("/sources")


def _driver(session: Session, form: SourceForm) -> DriverInfo | None:
    """Description of the chosen driver, None if no station reported it."""
    return catalog.offered_drivers(session).get(form.driver.strip())


def _control_context(session: Session, form: SourceForm) -> dict[str, object]:
    drivers = catalog.offered_drivers(session)
    return {"drivers": drivers, "driver": drivers.get(form.driver.strip())}


def _via_context(session: Session, form: SourceForm) -> dict[str, object]:
    servers = media_servers.list_servers(session)
    server = next((s for s in servers if s.id == form.media_server_id), None)
    if form.via == "media_server" and server is None and servers:
        server = servers[0]
        form.media_server_id = server.id
    computed = sources.computed_url(preview_source(form, server), server)
    return {"servers": servers, "server": server, "computed": computed}


def _source_form(
    request: Request,
    session: Session,
    form: SourceForm,
    *,
    is_new: bool,
    password_set: bool = False,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "source_form.html",
        {
            "active": "sources",
            "form": form,
            "is_new": is_new,
            "password_set": password_set,
            "errors": errors or [],
            **_via_context(session, form),
            **_control_context(session, form),
        },
        status_code=422 if errors else 200,
    )


# --- stations -----------------------------------------------------------------


@router.get("/stations")
def station_list(request: Request, session: SessionDep, settings: SettingsDep) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request, "stations.html", {"active": "stations", "rows": _station_rows(session, settings)}
    )


@router.get("/stations/table")
def station_table(request: Request, session: SessionDep, settings: SettingsDep) -> HTMLResponse:
    """The table alone: htmx reloads it every few seconds (online status)."""
    return TEMPLATES.TemplateResponse(
        request, "_stations_table.html", {"rows": _station_rows(session, settings)}
    )


def _station_rows(session: Session, settings: SettingsDep) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for station in stations.list_stations(session):
        rights = stations.list_rights(session, station.id)
        rows.append(
            {
                "station": station,
                "decoding": sum(r.decode for r in rights),
                "viewable": sum(r.view for r in rights),
                "status": heartbeat.station_status(session, station, settings.online_timeout_s),
            }
        )
    return rows


@router.get("/stations/new")
def station_new(request: Request, session: SessionDep) -> HTMLResponse:
    return _station_form(request, session, StationForm(), is_new=True)


@router.post("/stations/new")
def station_create(
    request: Request, session: SessionDep, bus: BusDep, form: Annotated[StationForm, Form()]
) -> Response:
    try:
        station = stations.create_station(session, form.to_create())
        input_profiles.set_station_control(session, station.id, form.to_control())
    except FormErrors as exc:
        session.rollback()
        return _station_form(request, session, form, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done(f"/stations/{station.id}/rights")


@router.get("/stations/{station_id}")
def station_edit(request: Request, session: SessionDep, station_id: str) -> HTMLResponse:
    station = stations.get_station(session, station_id)
    control = input_profiles.get_station_control(session, station_id)
    return _station_form(request, session, StationForm.from_station(station, control), is_new=False)


@router.post("/stations/{station_id}")
def station_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    station_id: str,
    form: Annotated[StationForm, Form()],
) -> Response:
    form.id = station_id
    try:
        stations.update_station(session, station_id, form.to_update())
        input_profiles.set_station_control(session, station_id, form.to_control())
    except FormErrors as exc:
        session.rollback()
        return _station_form(request, session, form, is_new=False, errors=_messages(exc))
    bus.sync(session)
    return _done("/stations")


@router.post("/stations/{station_id}/delete")
def station_delete(session: SessionDep, bus: BusDep, station_id: str) -> RedirectResponse:
    stations.delete_station(session, station_id)
    bus.sync(session)
    return _done("/stations")


def _station_form(
    request: Request,
    session: Session,
    form: StationForm,
    *,
    is_new: bool,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "station_form.html",
        {
            "active": "stations",
            "form": form,
            "is_new": is_new,
            "errors": errors or [],
            "profiles": input_profiles.list_profiles(session),
            "catalog": None if is_new else catalog.station_catalog(session, form.id),
        },
        status_code=422 if errors else 200,
    )


# --- rights -------------------------------------------------------------------


@router.get("/stations/{station_id}/rights")
def rights_page(request: Request, session: SessionDep, station_id: str) -> HTMLResponse:
    return _rights(request, session, station_id, "rights.html")


@router.post("/stations/{station_id}/rights/{source_id}")
def rights_save(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    station_id: str,
    source_id: str,
    form: Annotated[RightForm, Form()],
) -> HTMLResponse:
    """Save one row (htmx): returns the whole table, with a message."""
    try:
        stations.set_right(session, station_id, source_id, form.to_right())
    except FormErrors as exc:
        session.rollback()
        return _rights(
            request,
            session,
            station_id,
            "_rights_table.html",
            errors=[f"{source_id}: {m}" for m in _messages(exc)],
            edited={source_id: form},
        )
    bus.sync(session)
    return _rights(request, session, station_id, "_rights_table.html", saved=source_id)


@router.post("/stations/{station_id}/rights/{source_id}/delete")
def rights_delete(
    request: Request, session: SessionDep, bus: BusDep, station_id: str, source_id: str
) -> HTMLResponse:
    stations.delete_right(session, station_id, source_id)
    bus.sync(session)
    return _rights(request, session, station_id, "_rights_table.html", saved=source_id)


def _rights(
    request: Request,
    session: Session,
    station_id: str,
    template: str,
    *,
    errors: list[str] | None = None,
    saved: str | None = None,
    edited: dict[str, RightForm] | None = None,
) -> HTMLResponse:
    station = stations.get_station(session, station_id)
    existing: dict[str, Right] = {r.source_id: r for r in stations.list_rights(session, station_id)}
    rows = []
    for source in sources.list_sources(session):
        right = existing.get(source.id)
        if edited and source.id in edited:
            form = edited[source.id]  # keep what the user typed after a refusal
        elif right is not None:
            form = RightForm.from_right(right)
        else:
            form = RightForm()
        rows.append({"source": source, "form": form, "exists": right is not None})
    rows.sort(key=lambda r: (not r["exists"], _position(r["form"]), r["source"].id))
    return TEMPLATES.TemplateResponse(
        request,
        template,
        {
            "active": "stations",
            "station": station,
            "rows": rows,
            "decoding": sum(r.decode for r in existing.values()),
            "errors": errors or [],
            "saved": saved,
        },
        # htmx ignores 4xx answers: a refusal comes back as 200 with its message.
        status_code=200,
    )


def _position(form: RightForm) -> int:
    return int(form.position) if form.position.strip().isdigit() else 10**9
