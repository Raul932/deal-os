"""Placement slots. Stub until the production graph lands."""

from fastapi import APIRouter

from app.api.mocks import mock
from app.models.schemas import PreviewRequest, Slot, SlotPreview, SlotUpdate

router = APIRouter(tags=["slots"])


@router.patch("/slots/{slot_id}", response_model=Slot)
def update_slot(slot_id: int, body: SlotUpdate) -> Slot:
    return mock("slot", Slot)


@router.post("/slots/{slot_id}/preview", response_model=SlotPreview)
def preview_slot(slot_id: int, body: PreviewRequest) -> SlotPreview:
    return mock("slot_preview", SlotPreview)
