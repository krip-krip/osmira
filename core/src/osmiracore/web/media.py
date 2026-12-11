"""Pages to manage media servers: instances of module mediamtx (ADR 0010,
ADR 0019), read for SRT statistics and exposed paths either by the Core
("direct") or by the agent of the MediaMTX machine ("through an agent")."""

import ipaddress
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from osmiracore.api.deps import BusDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.models import Node, NodeStatus
from osmiracore.schemas import ExposedMedia, ExposedPath, PulledPathOut
from osmiracore.services import instances, labels, mediamtx, nodes, sources, srt
from osmiracore.services.errors import ConflictError, NotFoundError
from osmiracore.services.mediamtx import MediaMtxServer
from osmiracore.web.forms import FormError, MediaServerForm
from osmiracore.web.templating import TEMPLATES

router = APIRouter(include_in_schema=False)


def _done() -> RedirectResponse:
    return RedirectResponse("/nodes", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/media-servers")
def server_list() -> RedirectResponse:
    """No Media servers page: mediamtx instances are on the Nodes page."""
    return _done()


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
    node = session.get(Node, form.node_id)
    name = labels.named(node) if node else form.node_id
    if not addresses:
        return f"MediaMTX listens on port {port}: type the address of node {name}", False
    form.srt_address = f"{addresses[0]}:{port}"
    others = ", ".join(addresses[1:])
    hint = f" (other addresses of the node: {others})" if others else ""
    return f"port {port} from MediaMTX, address of node {name}{hint}", True


def _routable(address: str) -> bool:
    """An IPv4 address other machines may call: not loopback, not link-local
    (169.254.x.x, given by Windows to an interface without DHCP)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and not ip.is_loopback and not ip.is_link_local


@router.get("/media-servers/{server_id}/media")
def server_media(server_id: str) -> RedirectResponse:
    """Former page of the exposed media: now a section of the server's page."""
    return RedirectResponse(
        f"/media-servers/{server_id}#exposed-media", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/media-servers/{server_id}/exposed")
async def server_exposed(
    request: Request,
    session: SessionDep,
    collector: CollectorDep,
    settings: SettingsDep,
    server_id: str,
) -> HTMLResponse:
    """The exposed media section alone, reloaded every 5 s by the page (htmx)."""
    server = mediamtx.get_server(session, server_id)
    context = await _exposed_context(request, session, collector, settings, server)
    return TEMPLATES.TemplateResponse(request, "_exposed_media.html", context)


@dataclass
class ExposedRow:
    """One path of the exposed media section: in MediaMTX, or pulled by
    Osmira and missing there (path None)."""

    name: str
    path: ExposedPath | None
    pulled: PulledPathOut | None

    @property
    def origin(self) -> str:
        if self.path is not None:
            return self.path.origin
        return "osmira"


def exposed_rows(found: ExposedMedia) -> list[ExposedRow]:
    """Paths of MediaMTX and pulled paths together, sorted by name: a change
    of state never moves a row."""
    pulled = {p.path: p for p in found.pulled}
    rows = {p.name: ExposedRow(p.name, p, pulled.get(p.name)) for p in found.paths}
    for name, p in pulled.items():
        rows.setdefault(name, ExposedRow(name, None, p))
    return [rows[name] for name in sorted(rows)]


async def _exposed_context(
    request: Request,
    session: SessionDep,
    collector: CollectorDep,
    settings: SettingsDep,
    server: MediaMtxServer,
) -> dict[str, Any]:
    found = await srt.exposed_media(
        request.app.state.http,
        server,
        sources.sources_of_server(session, server.id),
        collector.states.get(server.id),
        pulled=sources.pulled_paths(session, server.id),
        cached=True,
    )
    stale = found.seconds_since is not None and found.seconds_since > settings.online_timeout_s
    return {
        "server": server,
        "found": found,
        "rows": exposed_rows(found),
        "stale": stale,
        "updated": datetime.fromtimestamp(time.time()).strftime("%H:%M:%S"),
        "source_labels": {s.id: s.label for s in sources.list_sources(session)},
    }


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
    return TEMPLATES.TemplateResponse(
        request, "_path_options.html", {"found": found, "server": server}
    )


@router.get("/media-servers/{server_id}")
async def server_edit(
    request: Request,
    session: SessionDep,
    collector: CollectorDep,
    settings: SettingsDep,
    server_id: str,
) -> HTMLResponse:
    """Settings of the server and, under them, its exposed media."""
    server = mediamtx.get_server(session, server_id)
    exposed = await _exposed_context(request, session, collector, settings, server)
    return _form(
        request,
        session,
        MediaServerForm.from_server(server),
        is_new=False,
        password_set=bool(server.api_password),
        exposed=exposed,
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
    exposed: dict[str, Any] | None = None,
) -> HTMLResponse:
    """`exposed`: context of the exposed media section; None: the section is
    loaded by htmx (after an error, or not shown for a new server)."""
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
            "exposed": exposed,
        },
        status_code=422 if errors else 200,
    )
