"""Drivers page: the camera drivers of the release (ADR 0024), read only."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from osmiracore.api.deps import SessionDep
from osmiracore.services import drivers, sources
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


@router.get("/drivers")
def driver_list(request: Request, session: SessionDep) -> HTMLResponse:
    labels = {s.id: s.label for s in sources.list_sources(session)}
    return TEMPLATES.TemplateResponse(
        request,
        "drivers.html",
        {"active": "drivers", "drivers": drivers.list_drivers(session), "source_labels": labels},
    )
