"""Pages to write declarative camera drivers (ADR 0018). Thin layer over services."""

import json
from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.services import drivers, sources
from osmiracore.services.errors import ConflictError, InvalidError
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


def _done() -> RedirectResponse:
    return RedirectResponse("/drivers", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/drivers")
def driver_list(request: Request, session: SessionDep) -> HTMLResponse:
    rows = [drivers.to_out(session, d) for d in drivers.list_drivers(session)]
    labels = {s.id: s.label for s in sources.list_sources(session)}
    return TEMPLATES.TemplateResponse(
        request,
        "drivers.html",
        {"active": "drivers", "drivers": rows, "source_labels": labels},
    )


@router.get("/drivers/new")
def driver_new(request: Request, example: str = "") -> HTMLResponse:
    """Empty form, or filled with an example shipped with the Core."""
    text = ""
    if example in drivers.examples():
        text = json.dumps(drivers.examples()[example], indent=2, ensure_ascii=False)
    return _form(request, text, is_new=True)


@router.post("/drivers/new")
def driver_create(
    request: Request, session: SessionDep, definition: Annotated[str, Form()]
) -> Response:
    try:
        drivers.create_driver(session, _decode(definition))
    except (InvalidError, ConflictError) as exc:
        session.rollback()
        return _form(request, definition, is_new=True, errors=[str(exc)])
    return _done()


@router.get("/drivers/{name}")
def driver_edit(request: Request, session: SessionDep, name: str) -> HTMLResponse:
    driver = drivers.to_out(session, drivers.get_driver(session, name))
    text = json.dumps(driver.definition, indent=2, ensure_ascii=False)
    return _form(request, text, is_new=False, driver=driver)


@router.post("/drivers/{name}")
def driver_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    name: str,
    definition: Annotated[str, Form()],
) -> Response:
    try:
        drivers.update_driver(session, name, _decode(definition))
    except InvalidError as exc:
        session.rollback()
        driver = drivers.to_out(session, drivers.get_driver(session, name))
        return _form(request, definition, is_new=False, driver=driver, errors=[str(exc)])
    bus.sync(session)  # instances using it get the new definition
    return _done()


@router.post("/drivers/{name}/delete")
def driver_delete(request: Request, session: SessionDep, name: str) -> Response:
    try:
        drivers.delete_driver(session, name)
    except ConflictError as exc:
        session.rollback()
        driver = drivers.to_out(session, drivers.get_driver(session, name))
        text = json.dumps(driver.definition, indent=2, ensure_ascii=False)
        return _form(request, text, is_new=False, driver=driver, errors=[str(exc)])
    return _done()


def _decode(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InvalidError(f"not valid JSON: {exc}") from None


def _form(
    request: Request,
    text: str,
    *,
    is_new: bool,
    driver: object = None,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "driver_form.html",
        {
            "active": "drivers",
            "text": text,
            "is_new": is_new,
            "driver": driver,
            "errors": errors or [],
            "examples": list(drivers.examples()),
        },
        status_code=422 if errors else 200,
    )
