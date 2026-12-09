"""Source shown on each instance output, chosen from the Core (ADR 0009)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from osmiracore.models import Instance, Right, Selection, Source
from osmiracore.schemas import (
    CellState,
    Matrix,
    MatrixDestination,
    MatrixSource,
    OutputSelection,
    PlayerOutput,
)
from osmiracore.services import instances, labels, sources
from osmiracore.services.errors import ConflictError, NotFoundError


def set_selection(session: Session, instance_id: str, output: int, source_id: str) -> None:
    instance = instances.get_instance(session, instance_id)
    source = sources.get_source(session, source_id)
    if not 1 <= output <= instance.outputs:
        raise NotFoundError(f"instance {labels.named(instance)} has no output {output}")
    right = session.get(Right, (instance_id, source_id))
    if right is None or not right.view:
        raise ConflictError(
            f"instance {labels.named(instance)} has no 'view' right on source "
            f"{labels.named(source)}"
        )

    selection = session.get(Selection, (instance_id, output))
    if selection is None:
        session.add(Selection(instance_id=instance_id, output=output, source_id=source_id))
    else:
        selection.source_id = source_id
    session.commit()


def output_selections(session: Session, instance: Instance) -> list[OutputSelection]:
    """One entry per output of the instance, source_id None when nothing is chosen."""
    chosen = {
        s.output: s.source_id
        for s in session.scalars(select(Selection).where(Selection.instance_id == instance.id))
    }
    return [
        OutputSelection(output=n, source_id=chosen.get(n)) for n in range(1, instance.outputs + 1)
    ]


# Player input state with pictures arriving (see modules/osmiracam/player/src/config.c).
STREAMING = "streaming"


def cell_state(
    source_id: str,
    *,
    allowed: bool,
    selected: str | None,
    shown: str | None,
    decoded: dict[str, str | None],
) -> CellState:
    """State of one cell. `selected`: the Core's choice for the output;
    `shown`: what the instance reports on it (None: unknown, e.g. offline);
    `decoded`: source id -> player state, for the sources the instance decodes."""
    if shown == source_id:
        return "shown"
    if selected == source_id:
        return "pending"  # stays so until the instance shows it, online or not
    if not allowed:
        return "forbidden"
    if source_id in decoded:
        return "ready" if decoded[source_id] == STREAMING else "no_signal"
    return "idle"


def build_matrix(
    session: Session,
    online: set[str] | None = None,
    outputs: dict[tuple[str, int], PlayerOutput] | None = None,
    decoded: dict[str, dict[str, str | None]] | None = None,
) -> Matrix:
    """`online`: ids of the instances currently online; `outputs`: what they
    report for each output (see services.status.output_states); `decoded`:
    per online instance, the sources it decodes and their state
    (services.status.decoded_sources)."""
    sources = [
        MatrixSource(source_id=c.id, label=c.label)
        for c in session.scalars(select(Source).order_by(func.lower(Source.label)))
    ]
    destinations: list[MatrixDestination] = []
    # Rows in the order people read them: by instance name, then id.
    for instance in sorted(
        instances.list_instances(session, receiving_only=True), key=lambda s: (s.label, s.id)
    ):
        allowed = list(
            session.scalars(
                select(Right.source_id)
                .where(Right.instance_id == instance.id, Right.view)
                .order_by(Right.position)
            )
        )
        for selection in output_selections(session, instance):
            state = (outputs or {}).get((instance.id, selection.output))
            shown = state.shown_source if state else None
            instance_decoded = (decoded or {}).get(instance.id, {})
            cells = {
                s.source_id: cell_state(
                    s.source_id,
                    allowed=s.source_id in allowed,
                    selected=selection.source_id,
                    shown=shown,
                    decoded=instance_decoded,
                )
                for s in sources
            }
            destinations.append(
                MatrixDestination(
                    instance_id=instance.id,
                    instance_label=instance.label,
                    output=selection.output,
                    selected=selection.source_id,
                    allowed=allowed,
                    online=instance.id in (online or set()),
                    connected=state.connected if state else None,
                    screen=state.screen if state else None,
                    shown=shown,
                    cells=cells,
                )
            )
    return Matrix(sources=sources, destinations=destinations)
