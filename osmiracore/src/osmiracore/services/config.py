"""Configuration sent to a station, with its version fingerprint (ADR 0008)."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Camera, InputProfile, Right
from osmiracore.schemas import (
    ConfigCamera,
    ConfigControl,
    ConfigInput,
    ConfigMedia,
    ConfigProfile,
    ProfileData,
    RightLevels,
    StationConfig,
)
from osmiracore.services import input_profiles, stations


def build_station_config(session: Session, station_id: str) -> StationConfig:
    """Cameras the station decodes, in position order, how to drive those it
    may control, and its gamepad settings, with a content version."""
    station = stations.get_station(session, station_id)
    rows = session.execute(
        select(Right, Camera)
        .join(Camera, Camera.id == Right.camera_id)
        .where(Right.station_id == station_id, Right.decode)
        .order_by(Right.position)
    ).all()

    config_cameras = [
        ConfigCamera(
            id=camera.id,
            label=camera.label,
            position=right.position,
            rights=RightLevels(decode=right.decode, view=right.view, control=right.control),
            media=ConfigMedia(
                srt_url=camera.media_srt_url,
                latency_ms=camera.media_latency_ms,
                codec=camera.media_codec,
                width=camera.media_width,
                height=camera.media_height,
                fps=camera.media_fps,
            ),
            control=_control(camera) if right.control else None,
        )
        for right, camera in rows
    ]
    station_out = stations.to_out(station)
    config_input = _input(session, station_id)
    content = {
        "station": station_out.model_dump(),
        "cameras": [c.model_dump() for c in config_cameras],
        "input": config_input.model_dump(),
    }
    return StationConfig(
        station=station_out,
        version=fingerprint(content),
        cameras=config_cameras,
        input=config_input,
    )


def _control(camera: Camera) -> ConfigControl | None:
    """Sent only to stations with the "control" right (credentials included)."""
    if camera.control_driver == "none":
        return None
    return ConfigControl(
        driver=camera.control_driver,
        host=camera.control_host,
        port=camera.control_port,
        username=camera.control_username,
        password=camera.control_password,
        options=camera.control_options or {},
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
