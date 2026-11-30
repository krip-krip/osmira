"""Configuration sent to a station, with its version fingerprint (ADR 0008)."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Driver, InputProfile, Right, Source
from osmiracore.schemas import (
    ConfigControl,
    ConfigInput,
    ConfigMedia,
    ConfigProfile,
    ConfigSource,
    ProfileData,
    RightLevels,
    StationConfig,
)
from osmiracore.services import input_profiles, stations


def build_station_config(session: Session, station_id: str) -> StationConfig:
    """Sources the station decodes, in position order, how to drive those it
    may control, and its gamepad settings, with a content version."""
    station = stations.get_station(session, station_id)
    rows = session.execute(
        select(Right, Source)
        .join(Source, Source.id == Right.source_id)
        .where(Right.station_id == station_id, Right.decode)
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
    station_out = stations.to_out(station)
    config_input = _input(session, station_id)
    content = {
        "station": station_out.model_dump(),
        "sources": [c.model_dump() for c in config_sources],
        "input": config_input.model_dump(),
    }
    return StationConfig(
        station=station_out,
        version=fingerprint(content),
        sources=config_sources,
        input=config_input,
    )


def _control(session: Session, source: Source) -> ConfigControl | None:
    """Sent only to stations with the "control" right (credentials included).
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


def _input(session: Session, station_id: str) -> ConfigInput:
    settings = input_profiles.get_station_control(session, station_id)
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
