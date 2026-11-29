"""Tally and UMD of the cameras (docs/modele-donnees.md, CameraState).

Set from the web page or by a module (mixer) through POST /api/tally and
POST /api/umd, pushed to the stations over SSE (services.events). Several
cameras may be on PGM at once: the mixer knows, the Core does not judge.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from osmiracore.models import Camera, CameraState, Right
from osmiracore.schemas import CameraStateOut, Tally
from osmiracore.services import cameras


@dataclass(frozen=True)
class Shown:
    """What a station shows for one camera."""

    tally: str
    umd_text: str  # forced text, or the camera's label
    label: str


def _to_out(camera: Camera, state: CameraState | None) -> CameraStateOut:
    umd = state.umd if state else None
    return CameraStateOut(
        camera_id=camera.id,
        label=camera.label,
        tally=state.tally if state else "off",  # type: ignore[arg-type]
        umd=umd,
        umd_text=umd or camera.label,
    )


def list_states(session: Session) -> list[CameraStateOut]:
    states = {s.camera_id: s for s in session.scalars(select(CameraState))}
    return [
        _to_out(camera, states.get(camera.id))
        for camera in session.scalars(select(Camera).order_by(Camera.id))
    ]


def get_state(session: Session, camera_id: str) -> CameraStateOut:
    camera = cameras.get_camera(session, camera_id)
    return _to_out(camera, session.get(CameraState, camera_id))


def _row(session: Session, camera_id: str) -> CameraState:
    cameras.get_camera(session, camera_id)  # 404 for an unknown camera
    state = session.get(CameraState, camera_id)
    if state is None:
        state = CameraState(camera_id=camera_id, tally="off", umd=None)
        session.add(state)
    return state


def set_tally(session: Session, camera_id: str, tally: Tally) -> CameraStateOut:
    _row(session, camera_id).tally = tally
    session.commit()
    return get_state(session, camera_id)


def set_umd(session: Session, camera_id: str, text: str | None) -> CameraStateOut:
    """Empty or blank text: back to the camera's label."""
    _row(session, camera_id).umd = (text or "").strip() or None
    session.commit()
    return get_state(session, camera_id)


def station_cameras(session: Session, station_id: str) -> dict[str, Shown]:
    """Tally and UMD text of the cameras a station decodes, in position order."""
    rows = session.execute(
        select(Camera, CameraState)
        .join(Right, Right.camera_id == Camera.id)
        .outerjoin(CameraState, CameraState.camera_id == Camera.id)
        .where(Right.station_id == station_id, Right.decode)
        .order_by(Right.position)
    ).all()
    return {
        camera.id: Shown(
            tally=state.tally if state else "off",
            umd_text=(state.umd if state else None) or camera.label,
            label=camera.label,
        )
        for camera, state in rows
    }


def stations_decoding(session: Session) -> dict[str, list[str]]:
    """camera id -> ids of the stations that decode it (web page)."""
    result: dict[str, list[str]] = {}
    for right in session.scalars(select(Right).where(Right.decode).order_by(Right.station_id)):
        result.setdefault(right.camera_id, []).append(right.station_id)
    return result
