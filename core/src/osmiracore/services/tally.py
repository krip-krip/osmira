"""Tally and UMD of the sources (docs/data-model.md, SourceState).

Set from the web page or by a module (mixer) through POST /api/tally and
POST /api/umd, pushed to the instances over SSE (services.events). Several
sources may be on PGM at once: the mixer knows, the Core does not judge.
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Right, Source, SourceState
from osmiracore.schemas import SourceStateOut, Tally
from osmiracore.services import sources


@dataclass(frozen=True)
class Shown:
    """What an instance shows for one source."""

    tally: str
    umd_text: str  # forced text, or the source's label
    label: str


def _to_out(source: Source, state: SourceState | None) -> SourceStateOut:
    umd = state.umd if state else None
    return SourceStateOut(
        source_id=source.id,
        label=source.label,
        tally=state.tally if state else "off",  # type: ignore[arg-type]
        umd=umd,
        umd_text=umd or source.label,
    )


def list_states(session: Session) -> list[SourceStateOut]:
    states = {s.source_id: s for s in session.scalars(select(SourceState))}
    return [
        _to_out(source, states.get(source.id))
        for source in session.scalars(select(Source).order_by(func.lower(Source.label)))
    ]


def get_state(session: Session, source_id: str) -> SourceStateOut:
    source = sources.get_source(session, source_id)
    return _to_out(source, session.get(SourceState, source_id))


def _row(session: Session, source_id: str) -> SourceState:
    sources.get_source(session, source_id)  # 404 for an unknown source
    state = session.get(SourceState, source_id)
    if state is None:
        state = SourceState(source_id=source_id, tally="off", umd=None)
        session.add(state)
    return state


def set_tally(session: Session, source_id: str, tally: Tally) -> SourceStateOut:
    _row(session, source_id).tally = tally
    session.commit()
    return get_state(session, source_id)


def set_umd(session: Session, source_id: str, text: str | None) -> SourceStateOut:
    """Empty or blank text: back to the source's label."""
    _row(session, source_id).umd = (text or "").strip() or None
    session.commit()
    return get_state(session, source_id)


def instance_sources(session: Session, instance_id: str) -> dict[str, Shown]:
    """Tally and UMD text of the sources an instance decodes, in position order."""
    rows = session.execute(
        select(Source, SourceState)
        .join(Right, Right.source_id == Source.id)
        .outerjoin(SourceState, SourceState.source_id == Source.id)
        .where(Right.instance_id == instance_id, Right.decode)
        .order_by(Right.position)
    ).all()
    return {
        source.id: Shown(
            tally=state.tally if state else "off",
            umd_text=(state.umd if state else None) or source.label,
            label=source.label,
        )
        for source, state in rows
    }


def node_sources(session: Session, node_id: str) -> dict[str, Shown]:
    """Tally and UMD text of the sources decoded on a node (its enabled
    instances together)."""
    from osmiracore.services import nodes  # here: nodes imports nothing of tally

    found: dict[str, Shown] = {}
    for instance in nodes.node_instances(session, node_id, enabled_only=True):
        for source_id, shown in instance_sources(session, instance.id).items():
            found.setdefault(source_id, shown)
    return found


def instances_decoding(session: Session) -> dict[str, list[tuple[str, str]]]:
    """source id -> (id, label) of the instances that decode it, by label (web page)."""
    result: dict[str, list[tuple[str, str]]] = {}
    query = (
        select(Right.source_id, Instance.id, Instance.label)
        .join(Instance, Instance.id == Right.instance_id)
        .where(Right.decode)
        .order_by(func.lower(Instance.label))
    )
    for source_id, instance_id, label in session.execute(query):
        result.setdefault(source_id, []).append((instance_id, label))
    return result
