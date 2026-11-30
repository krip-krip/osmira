"""/api/catalog: what the instances can do, as they reported it (ADR 0015)."""

from fastapi import APIRouter

from osmiracore.api.deps import SessionDep
from osmiracore.schemas import CatalogOut
from osmiracore.services import catalog

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("")
def get_catalog(session: SessionDep) -> CatalogOut:
    """Drivers known by at least one instance, and the last catalog of each instance."""
    return catalog.full_catalog(session)
