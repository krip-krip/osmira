"""Pages to manage sources, nodes, instances and instance rights."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from osmiracore.api.deps import BusDep, CodecsDep, CollectorDep, SessionDep, SettingsDep
from osmiracore.models import Right
from osmiracore.schemas import DriverInfo
from osmiracore.services import catalog, input_profiles, instances, mediamtx, nodes, sources
from osmiracore.services import status as heartbeat
from osmiracore.services.errors import ConflictError, InvalidError, NotFoundError
from osmiracore.services.nodes import CodecOf
from osmiracore.web.forms import (
    FormError,
    InstanceForm,
    NodeForm,
    RightForm,
    SourceForm,
    preview_source,
)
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
    media_instance_id: str = "",
    path: str = "",
    id: str = "",  # noqa: A002  (form field name)
    label: str = "",
) -> HTMLResponse:
    """Empty form, or prefilled from a media exposed by a media server."""
    form = SourceForm(id=id, label=label, media_instance_id=media_instance_id, path=path)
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
    """Description of the chosen driver, None if no instance reported it."""
    return catalog.offered_drivers(session).get(form.driver.strip())


def _control_context(session: Session, form: SourceForm) -> dict[str, object]:
    drivers = catalog.offered_drivers(session)
    return {"drivers": drivers, "driver": drivers.get(form.driver.strip())}


def _via_context(session: Session, form: SourceForm) -> dict[str, object]:
    servers = mediamtx.list_servers(session)
    server = next((s for s in servers if s.id == form.media_instance_id), None)
    if form.via == "media_server" and server is None and servers:
        server = servers[0]
        form.media_instance_id = server.id
    computed = sources.computed_url(
        preview_source(form, server), server.srt_address if server else None
    )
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


# --- nodes ---------------------------------------------------------------------


@router.get("/nodes")
def node_list(
    request: Request, session: SessionDep, settings: SettingsDep, codec_of: CodecsDep
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request, "nodes.html", {"active": "nodes", "rows": _node_rows(session, settings, codec_of)}
    )


@router.get("/nodes/table")
def node_table(
    request: Request, session: SessionDep, settings: SettingsDep, codec_of: CodecsDep
) -> HTMLResponse:
    """The table alone: htmx reloads it every few seconds (online status)."""
    return TEMPLATES.TemplateResponse(
        request, "_nodes_table.html", {"rows": _node_rows(session, settings, codec_of)}
    )


def _node_rows(
    session: Session, settings: SettingsDep, codec_of: CodecOf
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for node in nodes.list_nodes(session):
        status = heartbeat.node_status(session, node, settings.online_timeout_s)
        reports = {r.id: r for r in status.status.instances} if status.status else {}
        rows.append(
            {
                "node": node,
                "status": status,
                "decoding": nodes.count_decode(session, node.id),
                "h264": nodes.count_decode_h264(session, node.id, codec_of),
                "max_h264": nodes.max_h264(node),
                "used_outputs": nodes.used_outputs(session, node.id),
                "instances": [
                    {"instance": i, "report": reports.get(i.id)}
                    for i in nodes.node_instances(session, node.id)
                ],
            }
        )
    return rows


@router.get("/nodes/new")
def node_new(request: Request) -> HTMLResponse:
    return _node_form(request, None, NodeForm(), is_new=True)


@router.post("/nodes/new")
def node_create(
    request: Request, session: SessionDep, bus: BusDep, form: Annotated[NodeForm, Form()]
) -> Response:
    try:
        node = nodes.create_node(session, form.to_create())
    except FormErrors as exc:
        session.rollback()
        return _node_form(request, None, form, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done(f"/instances/new?node_id={node.id}")


@router.get("/nodes/{node_id}")
def node_edit(request: Request, session: SessionDep, node_id: str) -> HTMLResponse:
    node = nodes.get_node(session, node_id)
    return _node_form(request, session, NodeForm.from_node(node), is_new=False)


@router.post("/nodes/{node_id}")
def node_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
    node_id: str,
    form: Annotated[NodeForm, Form()],
) -> Response:
    form.id = node_id
    try:
        nodes.update_node(session, node_id, form.to_update(), codec_of)
    except FormErrors as exc:
        session.rollback()
        return _node_form(request, session, form, is_new=False, errors=_messages(exc))
    bus.sync(session)
    return _done("/nodes")


@router.post("/nodes/{node_id}/delete")
def node_delete(request: Request, session: SessionDep, bus: BusDep, node_id: str) -> Response:
    try:
        nodes.delete_node(session, node_id)
    except FormErrors as exc:
        session.rollback()
        node = nodes.get_node(session, node_id)
        return _node_form(
            request, session, NodeForm.from_node(node), is_new=False, errors=_messages(exc)
        )
    bus.sync(session)
    return _done("/nodes")


def _node_form(
    request: Request,
    session: Session | None,
    form: NodeForm,
    *,
    is_new: bool,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "node_form.html",
        {
            "active": "nodes",
            "form": form,
            "is_new": is_new,
            "errors": errors or [],
            "catalog": None
            if is_new or session is None
            else catalog.node_catalog(session, form.id),
            "instances": []
            if is_new or session is None
            else nodes.node_instances(session, form.id),
        },
        status_code=422 if errors else 200,
    )


# --- instances -----------------------------------------------------------------


@router.get("/instances")
def instance_list(
    request: Request, session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "instances.html",
        {"active": "instances", "rows": _instance_rows(session, collector, settings)},
    )


@router.get("/instances/table")
def instance_table(
    request: Request, session: SessionDep, collector: CollectorDep, settings: SettingsDep
) -> HTMLResponse:
    """The table alone: htmx reloads it every few seconds (what is shown)."""
    return TEMPLATES.TemplateResponse(
        request, "_instances_table.html", {"rows": _instance_rows(session, collector, settings)}
    )


def _instance_rows(
    session: Session, collector: CollectorDep, settings: SettingsDep
) -> list[dict[str, object]]:
    """Every instance, of every module. A mediamtx instance shows the state of
    its server (as on the Media servers page) instead of rights and player."""
    reports = heartbeat.instance_reports(session, settings.online_timeout_s)
    online = heartbeat.online_node_ids(session, settings.online_timeout_s)
    rows: list[dict[str, object]] = []
    for instance in instances.list_instances(session):
        if instance.module == mediamtx.MODULE:
            server = mediamtx.server_of(instance)
            state = mediamtx.state_of(
                session, server, collector.states.get(server.id), settings.online_timeout_s
            )
            rows.append({"instance": instance, "media_state": state})
            continue
        rights = instances.list_rights(session, instance.id)
        rows.append(
            {
                "instance": instance,
                "decoding": sum(r.decode for r in rights),
                "viewable": sum(r.view for r in rights),
                "node_online": instance.node_id in online,
                "report": reports.get(instance.id),
            }
        )
    return rows


@router.get("/instances/new")
def instance_new(request: Request, session: SessionDep, node_id: str = "") -> HTMLResponse:
    return _instance_form(
        request, session, InstanceForm(node_id=node_id, enabled=True), is_new=True
    )


@router.post("/instances/new")
def instance_create(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
    form: Annotated[InstanceForm, Form()],
) -> Response:
    try:
        instance = instances.create_instance(session, form.to_create(), codec_of)
        input_profiles.set_instance_control(session, instance.id, form.to_control())
    except FormErrors as exc:
        session.rollback()
        return _instance_form(request, session, form, is_new=True, errors=_messages(exc))
    bus.sync(session)
    return _done(f"/instances/{instance.id}/rights")


@router.get("/instances/{instance_id}")
def instance_edit(request: Request, session: SessionDep, instance_id: str) -> Response:
    instance = instances.get_instance(session, instance_id)
    if instance.module == mediamtx.MODULE:
        return _done(f"/media-servers/{instance_id}")
    control = input_profiles.get_instance_control(session, instance_id)
    return _instance_form(
        request, session, InstanceForm.from_instance(instance, control), is_new=False
    )


@router.post("/instances/{instance_id}")
def instance_update(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
    instance_id: str,
    form: Annotated[InstanceForm, Form()],
) -> Response:
    form.id = instance_id
    try:
        instances.update_instance(session, instance_id, form.to_update(), codec_of)
        input_profiles.set_instance_control(session, instance_id, form.to_control())
    except FormErrors as exc:
        session.rollback()
        return _instance_form(request, session, form, is_new=False, errors=_messages(exc))
    bus.sync(session)
    return _done("/instances")


@router.post("/instances/{instance_id}/delete")
def instance_delete(session: SessionDep, bus: BusDep, instance_id: str) -> RedirectResponse:
    instances.delete_instance(session, instance_id)
    bus.sync(session)
    return _done("/instances")


def _instance_form(
    request: Request,
    session: Session,
    form: InstanceForm,
    *,
    is_new: bool,
    errors: list[str] | None = None,
) -> HTMLResponse:
    return TEMPLATES.TemplateResponse(
        request,
        "instance_form.html",
        {
            "active": "instances",
            "form": form,
            "is_new": is_new,
            "errors": errors or [],
            "nodes": nodes.list_nodes(session),
            # MediaMTX servers have their own page (/media-servers).
            "modules": list(instances.RECEIVING_MODULES),
            "profiles": input_profiles.list_profiles(session),
        },
        status_code=422 if errors else 200,
    )


# --- rights -------------------------------------------------------------------


@router.get("/instances/{instance_id}/rights")
def rights_page(
    request: Request, session: SessionDep, codec_of: CodecsDep, instance_id: str
) -> HTMLResponse:
    return _rights(request, session, codec_of, instance_id, "rights.html")


@router.post("/instances/{instance_id}/rights/{source_id}")
def rights_save(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
    instance_id: str,
    source_id: str,
    form: Annotated[RightForm, Form()],
) -> HTMLResponse:
    """Save one row (htmx): returns the whole table, with a message."""
    try:
        instances.set_right(session, instance_id, source_id, form.to_right(), codec_of)
    except FormErrors as exc:
        session.rollback()
        return _rights(
            request,
            session,
            codec_of,
            instance_id,
            "_rights_table.html",
            errors=[f"{source_id}: {m}" for m in _messages(exc)],
            edited={source_id: form},
        )
    bus.sync(session)
    return _rights(request, session, codec_of, instance_id, "_rights_table.html", saved=source_id)


@router.post("/instances/{instance_id}/rights/{source_id}/delete")
def rights_delete(
    request: Request,
    session: SessionDep,
    bus: BusDep,
    codec_of: CodecsDep,
    instance_id: str,
    source_id: str,
) -> HTMLResponse:
    instances.delete_right(session, instance_id, source_id)
    bus.sync(session)
    return _rights(request, session, codec_of, instance_id, "_rights_table.html", saved=source_id)


def _rights(
    request: Request,
    session: Session,
    codec_of: CodecOf,
    instance_id: str,
    template: str,
    *,
    errors: list[str] | None = None,
    saved: str | None = None,
    edited: dict[str, RightForm] | None = None,
) -> HTMLResponse:
    instance = instances.get_instance(session, instance_id)
    if instance.node_id is None:
        raise NotFoundError(f"instance '{instance_id}' receives no sources: no rights")
    node = nodes.get_node(session, instance.node_id)
    existing: dict[str, Right] = {
        r.source_id: r for r in instances.list_rights(session, instance_id)
    }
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
            "active": "instances",
            "instance": instance,
            "node": node,
            "rows": rows,
            "decoding": sum(r.decode for r in existing.values()),
            # The node's decoders are shared by all its instances.
            "node_decoding": nodes.count_decode(session, node.id),
            # H.264 sources decoded on the node (codec known) and its limit (ADR 0020).
            "node_h264": nodes.count_decode_h264(session, node.id, codec_of),
            "max_h264": nodes.max_h264(node),
            "h264_sources": {r["source"].id for r in rows if codec_of(r["source"]) == nodes.H264},
            "errors": errors or [],
            "saved": saved,
        },
        # htmx ignores 4xx answers: a refusal comes back as 200 with its message.
        status_code=200,
    )


def _position(form: RightForm) -> int:
    return int(form.position) if form.position.strip().isdigit() else 10**9
