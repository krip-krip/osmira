"""Pages to manage media servers: instances of module mediamtx (ADR 0010,
ADR 0019), read for SRT statistics and exposed paths either by the Core
("direct") or by the agent of the MediaMTX machine ("through an agent")."""

import ipaddress
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from osmiracore.api.deps import BusDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.models import NodeStatus
from osmiracore.services import instances, mediamtx, nodes, sources, srt
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.mediamtx import MediaMtxServer
from osmiracore.web.forms import FormError, MediaServerForm
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


def _done() -> RedirectResponse:
    return RedirectResponse("/media-servers", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/media-servers")
def server_list(
    request: Request, session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "media_servers.html",
        {"active": "media", "servers": _server_rows(session, collector, settings)},
    )


@router.get("/media-servers/table")
def server_table(
    request: Request, session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> HTMLResponse:
    """The table alone: htmx reloads it every few seconds (state of each server)."""
    return TEMPLATES.TemplateResponse(
        request,
        "_media_servers_table.html",
        {"servers": _server_rows(session, collector, settings)},
    )


def _server_rows(
    session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for server in mediamtx.list_servers(session):
        state = mediamtx.state_of(
            session, server, collector.states.get(server.id), settings.online_timeout_s
        )
        rows.append({**asdict(server), "state": state})
    return rows


@router.get("/media-servers/new")
def server_new(request: Request, session: SessionDep) -> HTMLResponse:
    return _form(request, session, MediaServerForm(enabled=True), is_new=True)


@router.post("/media-servers/new")
def server_create(
    request: Request, session: SessionDep, bus: BusDep, form: Annotated[MediaServerForm, Form()]
) -> Response:
    try:
        instances.create_instance(session, form.to_create())
    except (FormError, ConflictError) as exc:
        session.rollback()
        return _form(request, session, form, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done()


@router.post("/media-servers/detect")
async def server_detect(
    request: Request,
    session: SessionDep,
    collector: CollectorDep,
    form: Annotated[MediaServerForm, Form()],
) -> HTMLResponse:
    """Detect button: read srtAddress in the MediaMTX configuration (htmx).
    Through an agent: the port from its last report, the host among the
    addresses its node reports."""
    if form.by_agent:
        message, ok = _detect_by_agent(session, collector, form)
        return TEMPLATES.TemplateResponse(
            request, "_srt_address.html", {"form": form, "message": message, "ok": ok}
        )
    server = MediaMtxServer(
        id=form.id or "new",
        label=form.label,
        api_url=form.api_url.strip().rstrip("/"),
        srt_address="",
        api_username=form.api_username.strip() or None,
        api_password=form.api_password or None,
    )
    found = await srt.exposed_media(request.app.state.http, server, [])
    if found.srt_address_detected:
        form.srt_address = found.srt_address_detected
    message = (
        f"detected in MediaMTX: {found.srt_address_detected}"
        if found.srt_address_detected
        else f"not detected ({found.error or 'SRT disabled in MediaMTX'})"
    )
    return TEMPLATES.TemplateResponse(
        request,
        "_srt_address.html",
        {"form": form, "message": message, "ok": bool(found.srt_address_detected)},
    )


def _detect_by_agent(
    session: SessionDep, collector: CollectorDep, form: MediaServerForm
) -> tuple[str, bool]:
    state = collector.states.get(form.id) if form.id else None
    if state is None or state.read_at is None or not state.reachable:
        return (
            "not detected: no report from the agent yet (save, start the agent, then try again)",
            False,
        )
    listen = str(state.raw_config.get("srtAddress") or "")
    port = listen.rsplit(":", 1)[-1] if ":" in listen else ""
    if not state.raw_config.get("srt", True) or not port:
        return "not detected: SRT disabled in MediaMTX", False
    row = session.get(NodeStatus, form.node_id)
    addresses = [a for a in (row.payload.get("addresses") or [] if row else []) if _routable(a)]
    if not addresses:
        return f"MediaMTX listens on port {port}: type the address of node {form.node_id}", False
    form.srt_address = f"{addresses[0]}:{port}"
    others = ", ".join(addresses[1:])
    hint = f" (other addresses of the node: {others})" if others else ""
    return f"port {port} from MediaMTX, address of node {form.node_id}{hint}", True


def _routable(address: str) -> bool:
    """An IPv4 address other machines may call: not loopback, not link-local
    (169.254.x.x, given by Windows to an interface without DHCP)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and not ip.is_loopback and not ip.is_link_local


@router.get("/media-servers/{server_id}/media")
async def server_media(
    request: Request, session: SessionDep, collector: CollectorDep, server_id: str
) -> HTMLResponse:
    """Media exposed by the server: read live, or the agent's last report."""
    server = mediamtx.get_server(session, server_id)
    found = await srt.exposed_media(
        request.app.state.http,
        server,
        sources.sources_of_server(session, server_id),
        collector.states.get(server_id),
    )
    return TEMPLATES.TemplateResponse(
        request, "media_exposed.html", {"active": "media", "server": server, "found": found}
    )


@router.get("/media-servers/{server_id}/path-options")
async def server_path_options(
    request: Request, session: SessionDep, collector: CollectorDep, server_id: str
) -> HTMLResponse:
    """<datalist> of the exposed paths, for the source form (htmx)."""
    server = mediamtx.get_server(session, server_id)
    found = await srt.exposed_media(
        request.app.state.http,
        server,
        sources.sources_of_server(session, server_id),
        collector.states.get(server_id),
    )
    return TEMPLATES.TemplateResponse(request, "_path_options.html", {"found": found})


@router.get("/media-servers/{server_id}")
def server_edit(request: Request, session: SessionDep, server_id: str) -> HTMLResponse:
    server = mediamtx.get_server(session, server_id)
    return _form(
        request,
        session,
        MediaServerForm.from_server(server),
        is_new=False,
        password_set=bool(server.api_password),
    )


@router.post("/media-servers/{server_id}")
def server_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    server_id: str,
    form: Annotated[MediaServerForm, Form()],
) -> Response:
    form.id = server_id
    try:
        instances.update_instance(session, server_id, form.to_update())
    except (FormError, NotFoundError, ConflictError) as exc:
        session.rollback()
        return _form(request, session, form, is_new=False, errors=_messages(exc))
    bus.sync(session)  # a new SRT address changes the URL of its sources
    return _done()


@router.post("/media-servers/{server_id}/delete")
def server_delete(request: Request, session: SessionDep, bus: BusDep, server_id: str) -> Response:
    mediamtx.get_instance(session, server_id)
    try:
        instances.delete_instance(session, server_id)
    except ConflictError as exc:
        session.rollback()
        server = mediamtx.get_server(session, server_id)
        return _form(
            request,
            session,
            MediaServerForm.from_server(server),
            is_new=False,
            password_set=bool(server.api_password),
            errors=[str(exc)],
        )
    bus.sync(session)
    return _done()


def _messages(exc: Exception) -> list[str]:
    return exc.messages if isinstance(exc, FormError) else [str(exc)]


def _form(
    request: Request,
    session: SessionDep,
    form: MediaServerForm,
    *,
    is_new: bool,
    password_set: bool = False,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "media_server_form.html",
        {
            "active": "media",
            "form": form,
            "nodes": nodes.list_nodes(session),
            "is_new": is_new,
            "password_set": password_set,
            "errors": errors or [],
        },
        status_code=422 if errors else 200,
    )
