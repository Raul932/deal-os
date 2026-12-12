"""The Vault: the organization's published inventory across productions."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentOrg, Db
from app.models.schemas import Slot, SlotStatus
from app.services import vault

router = APIRouter(tags=["vault"])


@router.get("/vault", response_model=list[Slot])
def list_vault(
    org: CurrentOrg,
    conn: Db,
    request: Request,
    category: str | None = None,
    status: SlotStatus | None = None,
    production_id: int | None = None,
) -> list[Slot]:
    """The organization's published, reserved and sold slots; `status` lists only that status
    instead (any status). `category` matches case- and accent-insensitively."""
    return vault.list_vault(
        conn,
        org.id,
        category=category,
        status=status,
        production_id=production_id,
        media_base=str(request.base_url),
    )
