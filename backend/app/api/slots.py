"""Placement slots: the human review of an analysis. Previews stay a stub until #27."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.api.mocks import mock
from app.models.schemas import PreviewRequest, Slot, SlotPreview, SlotUpdate
from app.services import slots

router = APIRouter(tags=["slots"])


@router.patch("/slots/{slot_id}", response_model=Slot)
def update_slot(slot_id: int, body: SlotUpdate, org: CurrentOrg, conn: Db) -> Slot:
    """Approves, rejects or reprices a slot; the change is saved. A price is rounded to cents.
    Errors: 422 for an empty body or a price that is not above 0, 409 for a slot that is no
    longer in review (published, reserved, sold) or for approving an unsafe slot, 404 for
    another organization's slot."""
    try:
        slot = slots.update_slot(conn, org.id, slot_id, body)
    except slots.SlotInvalid as error:
        raise HTTPException(422, str(error)) from None
    except slots.SlotConflict as error:
        raise HTTPException(409, str(error)) from None
    if slot is None:
        raise HTTPException(404, f"Unknown slot: {slot_id}")
    return slot


@router.post("/slots/{slot_id}/preview", response_model=SlotPreview)
def preview_slot(slot_id: int, body: PreviewRequest) -> SlotPreview:
    return mock("slot_preview", SlotPreview)
