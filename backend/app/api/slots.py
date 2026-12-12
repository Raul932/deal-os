"""Placement slots: the human review of an analysis, and concept previews."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import CurrentOrg, Db, image_gen, llm_http_errors
from app.models.schemas import PreviewRequest, Slot, SlotPreview, SlotUpdate
from app.services import analysis_runs, previews, slots
from app.services.images import ImageClient

router = APIRouter(tags=["slots"])


@router.patch("/slots/{slot_id}", response_model=Slot)
def update_slot(
    slot_id: int, body: SlotUpdate, org: CurrentOrg, conn: Db, request: Request
) -> Slot:
    """Approves, rejects or reprices a slot; the change is saved. A price is rounded to cents.
    Errors: 422 for an empty body or a price that is not above 0, 409 for a slot that is no
    longer in review (published, reserved, sold) or for approving an unsafe slot, 404 for
    another organization's slot, 409 also while its production is being analyzed."""
    production_id = slots.slot_production_id(conn, org.id, slot_id)
    if production_id is not None and analysis_runs.is_busy(conn, production_id):
        raise HTTPException(409, "The analysis of this script is still running")
    try:
        slot = slots.update_slot(conn, org.id, slot_id, body, str(request.base_url))
    except slots.SlotInvalid as error:
        raise HTTPException(422, str(error)) from None
    except slots.SlotConflict as error:
        raise HTTPException(409, str(error)) from None
    if slot is None:
        raise HTTPException(404, f"Unknown slot: {slot_id}")
    return slot


@router.post("/slots/{slot_id}/preview", response_model=SlotPreview)
def preview_slot(
    slot_id: int,
    body: PreviewRequest,
    org: CurrentOrg,
    conn: Db,
    request: Request,
    client: Annotated[ImageClient, Depends(image_gen)],
) -> SlotPreview:
    """A "Concept preview" image of the brand's product in the slot's scene, subtle or hero,
    made with the brand's packshot as the reference. The same slot, brand and variant is
    served from the slot the second time. Errors: 404 for another organization's slot, 409
    for an internal, unsafe or rejected slot, 422 for a brand with no packshot, 502 when the
    image model fails, 503 for a missing key or a demo-mode cache miss."""
    with llm_http_errors():
        try:
            return previews.generate_preview(
                conn, org.id, slot_id, body.brand, body.variant, str(request.base_url), client
            )
        except previews.PreviewError as error:
            raise HTTPException(error.status, str(error)) from None
