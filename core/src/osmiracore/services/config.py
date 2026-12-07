"""Configuration sent to a node: its instances, each with its own
configuration and version, and a node version (ADR 0008, ADR 0019)."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Driver, InputProfile, Right, Source
from osmiracore.schemas import (
    ConfigControl,
    ConfigInput,
    ConfigInstanceHeader,
    ConfigMedia,
    ConfigNodeHeader,
    ConfigProfile,
    ConfigSource,
    InstanceConfig,
    MediaMtxConfig,
    NodeConfig,
    NodeConfigInstance,
    ProfileData,
    RightLevels,
)
from osmiracore.services import input_profiles, instances, mediamtx, nodes


def build_node_config(session: Session, node_id: str) -> NodeConfig:
    """The enabled instances of the node, with their configurations. The node
    version changes when the node or any of its instances changes."""
    node = nodes.get_node(session, node_id)
    items = [
        NodeConfigInstance(
            id=instance.id,
            module=instance.module,
            version=(built := build_module_config(session, instance.id)).version,
            config=built,
        )
        for instance in nodes.node_instances(session, node_id, enabled_only=True)
    ]
    header = ConfigNodeHeader(id=node.id, label=node.label)
    content = {
        "node": header.model_dump(),
        "instances": [{"id": i.id, "module": i.module, "version": i.version} for i in items],
    }
    return NodeConfig(node=header, version=fingerprint(content), instances=items)


def build_module_config(session: Session, instance_id: str) -> InstanceConfig | MediaMtxConfig:
    """The configuration of an instance, in the shape of its module."""
    if instances.get_instance(session, instance_id).module == mediamtx.MODULE:
        return build_mediamtx_config(session, instance_id)
    return build_instance_config(session, instance_id)


def build_mediamtx_config(session: Session, instance_id: str) -> MediaMtxConfig:
    """Where the agent reads the MediaMTX API, with the credentials."""
    server = mediamtx.get_server(session, instance_id)
    header = ConfigInstanceHeader(id=server.id, label=server.label, outputs=0)
    content = {
        "instance": header.model_dump(),
        "api_url": server.api_url,
        "api_username": server.api_username,
        "api_password": server.api_password,
    }
    return MediaMtxConfig(
        instance=header,
        version=fingerprint(content),
        api_url=server.api_url,
        api_username=server.api_username,
        api_password=server.api_password,
    )


def build_instance_config(session: Session, instance_id: str) -> InstanceConfig:
    """Sources the instance may show, in position order (it decodes a window
    of them, ADR 0022), how to drive those it may control, and its gamepad
    settings, with a content version."""
    instance = instances.get_instance(session, instance_id)
    rows = session.execute(
        select(Right, Source)
        .join(Source, Source.id == Right.source_id)
        .where(Right.instance_id == instance_id, Right.view)
        .order_by(Right.position)
    ).all()

    config_sources = [
        ConfigSource(
            id=source.id,
            label=source.label,
            position=right.position,
            rights=RightLevels(decode=right.decode, view=right.view, control=right.control),
            media=ConfigMedia(
                srt_url=source.media_srt_url,
                type=source.media_type,
                latency_ms=source.media_latency_ms,
                codec=source.media_codec,
                width=source.media_width,
                height=source.media_height,
                fps=source.media_fps,
            ),
            control=_control(session, source) if right.control else None,
        )
        for right, source in rows
    ]
    instance_out = ConfigInstanceHeader(
        id=instance.id, label=instance.label, outputs=instance.outputs
    )
    config_input = _input(session, instance_id)
    content = {
        "instance": instance_out.model_dump(),
        "sources": [c.model_dump() for c in config_sources],
        "input": config_input.model_dump(),
    }
    return InstanceConfig(
        instance=instance_out,
        version=fingerprint(content),
        sources=config_sources,
        input=config_input,
    )


def _control(session: Session, source: Source) -> ConfigControl | None:
    """Sent only to instances with the "control" right (credentials included).
    A declarative driver goes with its definition (ADR 0018): changing it
    changes the version of the configs that use it."""
    if source.control_driver == "none":
        return None
    declarative = session.get(Driver, source.control_driver)
    return ConfigControl(
        driver=source.control_driver,
        host=source.control_host,
        port=source.control_port,
        username=source.control_username,
        password=source.control_password,
        options=source.control_options or {},
        definition=declarative.definition if declarative else None,
    )


def _input(session: Session, instance_id: str) -> ConfigInput:
    settings = input_profiles.get_instance_control(session, instance_id)
    profile = None
    if settings.profile_id is not None:
        row = session.get(InputProfile, settings.profile_id)
        if row is not None:
            data = ProfileData.model_validate(row.data)
            profile = ConfigProfile(id=row.id, label=row.label, **data.model_dump())
    return ConfigInput(output=settings.output, profile=profile)


def fingerprint(content: dict) -> str:
    """SHA-256 of canonical JSON: same content, same version, on any machine."""
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
