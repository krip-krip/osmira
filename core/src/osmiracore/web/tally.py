"""Tally page: tally and UMD of every source. Thin layer over services."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.schemas import TallyIn, UmdIn
from osmiracore.services import tally
from osmiracore.services.errors import NotFoundError
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


@router.get("/tally")
def tally_page(request: Request, session: SessionDep) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request, "tally.html", {"active": "tally", **_context(session, None)}
    )


@router.get("/tally/table")
def tally_table(request: Request, session: SessionDep) -> HTMLResponse:
    """The table alone: htmx reloads it every few seconds."""
    return _table(request, session)


@router.post("/tally/set")
def tally_set(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    source_id: Annotated[str, Form()],
    tally_value: Annotated[str, Form(alias="tally")],
) -> HTMLResponse:
    try:
        data = TallyIn(source_id=source_id, tally=tally_value)  # type: ignore[arg-type]
        tally.set_tally(session, data.source_id, data.tally)
    except (ValidationError, NotFoundError) as exc:
        session.rollback()
        return _table(request, session, _message(exc))
    bus.sync(session)
    return _table(request, session)


@router.post("/tally/umd")
def tally_umd(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    source_id: Annotated[str, Form()],
    text: Annotated[str, Form()] = "",
) -> HTMLResponse:
    try:
        data = UmdIn(source_id=source_id, text=text)
        tally.set_umd(session, data.source_id, data.text)
    except (ValidationError, NotFoundError) as exc:
        session.rollback()
        return _table(request, session, _message(exc))
    bus.sync(session)
    return _table(request, session, saved=source_id)


def _message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    return str(exc)


def _context(session: SessionDep, error: str | None, saved: str | None = None) -> dict[str, object]:
    return {
        "states": tally.list_states(session),
        "instances": tally.instances_decoding(session),
        "error": error,
        "saved": saved,  # the row whose UMD was just saved gets a short green wash
    }


def _table(
    request: Request, session: SessionDep, error: str | None = None, saved: str | None = None
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(request, "_tally_table.html", _context(session, error, saved))
