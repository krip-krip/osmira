"""/api/tally and /api/umd: tally and UMD of the cameras, for the web page and
the modules (mixer). Pushed to the stations over SSE ('tally', 'umd')."""

from fastapi import APIRouter

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.schemas import CameraStateOut, TallyIn, UmdIn
from osmiracore.services import tally

router = APIRouter(prefix="/api", tags=["tally"])


@router.get("/tally")
def list_tally(session: SessionDep) -> list[CameraStateOut]:
    """Tally and UMD of every camera."""
    return tally.list_states(session)


@router.post("/tally")
def set_tally(data: TallyIn, session: SessionDep, bus: BusDep) -> CameraStateOut:
    """Set a camera's tally (off, pvw, pgm). Other cameras are left as they are:
    to move PGM from one camera to another, send both."""
    state = tally.set_tally(session, data.camera_id, data.tally)
    bus.sync(session)
    return state


@router.post("/umd")
def set_umd(data: UmdIn, session: SessionDep, bus: BusDep) -> CameraStateOut:
    """Force the text of a camera's UMD; empty or null: back to its label."""
    state = tally.set_umd(session, data.camera_id, data.text)
    bus.sync(session)
    return state
