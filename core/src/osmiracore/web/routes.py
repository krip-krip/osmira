"""Routing page (the matrix, ADR 0009). Thin layer over services, like the REST API."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from osmiracore.api.deps import BusDep, SessionDep, SettingsDep
from osmiracore.services import selection, tally
from osmiracore.services import status as heartbeat
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.web.templating import STATIC_DIR, TEMPLATES

__all__ = ["STATIC_DIR", "router"]

router = APIRouter(include_in_schema=False)


@router.get("/")
def overview(request: Request, session: SessionDep, settings: SettingsDep) -> HTMLResponse:
    """Overview: the routing grid until the Overview page has its own content."""
    return _matrix_page(request, session, settings, "overview")


@router.get("/routing")
def routing_page(request: Request, session: SessionDep, settings: SettingsDep) -> HTMLResponse:
    return _matrix_page(request, session, settings, "routing")


@router.get("/matrix")
def matrix_page() -> RedirectResponse:
    """Former name of the Routing page."""
    return RedirectResponse("/routing", status_code=status.HTTP_301_MOVED_PERMANENTLY)


def _matrix_page(
    request: Request, session: SessionDep, settings: SettingsDep, active: str
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "routing.html",
        {"active": active, "error": None, **_grid_context(session, settings)},
    )


@router.get("/setup")
def setup_page(request: Request, settings: SettingsDep) -> HTMLResponse:
    """Core setup, read only for now: how this Core runs."""
    return TEMPLATES.TemplateResponse(
        request, "setup.html", {"active": "setup", "settings": settings}
    )


@router.get("/routing/grid")
def matrix_grid(request: Request, session: SessionDep, settings: SettingsDep) -> HTMLResponse:
    """The grid alone: htmx reloads it every few seconds."""
    return _grid(request, session, settings)


@router.post("/routing/select")
def matrix_select(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    bus: BusDep,
    instance_id: Annotated[str, Form()],
    output: Annotated[int, Form()],
    source_id: Annotated[str, Form()],
) -> HTMLResponse:
    """Click on a cell: show this source on this instance output."""
    try:
        selection.set_selection(session, instance_id, output, source_id)
    except (NotFoundError, ConflictError) as exc:
        session.rollback()
        return _grid(request, session, settings, error=str(exc))
    bus.sync(session)
    return _grid(request, session, settings)


def _matrix(session: SessionDep, settings: SettingsDep) -> object:
    online = heartbeat.online_instance_ids(session, settings.online_timeout_s)
    outputs = heartbeat.output_states(session, settings.online_timeout_s)
    decoded = heartbeat.decoded_sources(session, settings.online_timeout_s)
    return selection.build_matrix(session, online, outputs, decoded)


def _grid(
    request: Request, session: SessionDep, settings: SettingsDep, error: str | None = None
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request, "_routing_grid.html", {"error": error, **_grid_context(session, settings)}
    )


def _grid_context(session: SessionDep, settings: SettingsDep) -> dict[str, object]:
    """The matrix and the tally of every source (badges in the row and column heads)."""
    tallies = {s.source_id: s.tally for s in tally.list_states(session)}
    return {"matrix": _matrix(session, settings), "tallies": tallies}
