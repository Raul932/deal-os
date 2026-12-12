"""The Vault: every published slot across productions. Stub until the production graph lands."""

from fastapi import APIRouter

from app.api.mocks import mock_list
from app.models.schemas import Slot, SlotStatus

router = APIRouter(tags=["vault"])


@router.get("/vault", response_model=list[Slot])
def list_vault(
    category: str | None = None,
    status: SlotStatus | None = None,
    production_id: int | None = None,
) -> list[Slot]:
    return mock_list("vault", Slot)
