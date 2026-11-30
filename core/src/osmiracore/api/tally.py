"""/api/tally and /api/umd: tally and UMD of the sources, for the web page and
the modules (mixer). Pushed to the instances over SSE ('tally', 'umd')."""

from fastapi import APIRouter

from osmiracore.api.deps import BusDep, SessionDep
from osmiracore.schemas import SourceStateOut, TallyIn, UmdIn
from osmiracore.services import tally

router = APIRouter(prefix="/api", tags=["tally"])


@router.get("/tally")
def list_tally(session: SessionDep) -> list[SourceStateOut]:
    """Tally and UMD of every source."""
    return tally.list_states(session)


@router.post("/tally")
def set_tally(data: TallyIn, session: SessionDep, bus: BusDep) -> SourceStateOut:
    """Set a source's tally (off, pvw, pgm). Other sources are left as they are:
    to move PGM from one source to another, send both."""
    state = tally.set_tally(session, data.source_id, data.tally)
    bus.sync(session)
    return state


@router.post("/umd")
def set_umd(data: UmdIn, session: SessionDep, bus: BusDep) -> SourceStateOut:
    """Force the text of a source's UMD; empty or null: back to its label."""
    state = tally.set_umd(session, data.source_id, data.text)
    bus.sync(session)
    return state
