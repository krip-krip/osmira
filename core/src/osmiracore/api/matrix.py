"""/api/matrix: routing matrix for the admin interface."""

from fastapi import APIRouter

from osmiracore.api.deps import SessionDep, SettingsDep
from osmiracore.schemas import Matrix
from osmiracore.services import selection
from osmiracore.services import status as heartbeat

router = APIRouter(prefix="/api/matrix", tags=["matrix"])


@router.get("")
def get_matrix(session: SessionDep, settings: SettingsDep) -> Matrix:
    """Sources x destinations (instance outputs), with current selections
    and, for online instances, what each output reports (screen, source shown).
    `cells`: state of each source on each output (shown, pending, ready,
    no_signal, idle, forbidden), the colours of the Matrix page.

    To switch, PUT /api/instances/{instance_id}/outputs/{output}/selection.
    """
    online = heartbeat.online_instance_ids(session, settings.online_timeout_s)
    outputs = heartbeat.output_states(session, settings.online_timeout_s)
    decoded = heartbeat.decoded_sources(session, settings.online_timeout_s)
    return selection.build_matrix(session, online, outputs, decoded)
