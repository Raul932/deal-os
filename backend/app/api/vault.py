"""The Vault: the organization's published inventory across productions."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from app.api.deps import CurrentOrg, Db, image_gen
from app.models.schemas import (
    Slot,
    SlotRelease,
    SlotStatus,
    VaultOverview,
    VaultSlot,
    VaultSlotUpdate,
)
from app.services import analysis_runs, holds, slots, vault, vault_images, vault_overview
from app.services.images import ImageClient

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


@router.get("/vault/overview", response_model=VaultOverview)
def vault_overview_route(
    org: CurrentOrg,
    conn: Db,
    request: Request,
    background: BackgroundTasks,
    client: Annotated[ImageClient, Depends(image_gen)],
) -> VaultOverview:
    """The Vault screen in one response: the published, reserved and sold slots, each with
    the live deals that list it in Tier 2 and the hold each deal has, and the count and value
    of the slots in review, available, reserved and sold. A card whose picture is missing gets
    it made in the background (`image_pending` meanwhile); the response never waits for it."""
    media_base = str(request.base_url)
    result, unmet = vault_overview.overview_and_unmet(conn, org.id, media_base)
    claimed = vault_images.claim(unmet)
    if claimed:
        background.add_task(vault_images.run, org.id, claimed, media_base, client)
        started = {w.slot_id for w in claimed}
        result.slots = [
            s.model_copy(update={"image_pending": True}) if s.id in started else s
            for s in result.slots
        ]
    return result


@router.patch("/vault/slots/{slot_id}", response_model=VaultSlot)
def update_vault_slot(
    slot_id: int, body: VaultSlotUpdate, org: CurrentOrg, conn: Db, request: Request
) -> VaultSlot:
    """Reprices an available slot or, with `published: false`, takes it out of the Vault: it
    is approved again in its production's review. A price is rounded to cents; saved deals
    keep the price they were built with. Errors: 422 for an empty body or a price that is not
    above 0, 409 for a reserved or sold slot (release it first) and while its production is
    being analyzed, 404 for another organization's slot."""
    production_id = slots.slot_production_id(conn, org.id, slot_id)
    if production_id is not None and analysis_runs.is_busy(conn, production_id):
        raise HTTPException(409, "The analysis of this script is still running")
    try:
        slot = vault_overview.update_vault_slot(conn, org.id, slot_id, body, str(request.base_url))
    except vault_overview.VaultInvalid as error:
        raise HTTPException(422, str(error)) from None
    except vault_overview.VaultConflict as error:
        raise HTTPException(409, str(error)) from None
    if slot is None:
        raise HTTPException(404, f"Unknown slot: {slot_id}")
    return slot


@router.post("/vault/slots/{slot_id}/release", response_model=VaultSlot)
def release_slot(
    slot_id: int, body: SlotRelease, org: CurrentOrg, conn: Db, request: Request
) -> VaultSlot:
    """Ends one deal's hold on the slot, for a client who took Tier 1 only: the deal keeps
    its status, and the slot is available again unless another deal holds it. Errors: 404 for
    another organization's slot, 409 when that deal does not hold the slot."""
    media_base = str(request.base_url)
    if vault_overview.vault_slot(conn, org.id, slot_id, media_base) is None:
        raise HTTPException(404, f"Unknown slot: {slot_id}")
    if not holds.release(conn, org.id, slot_id, body.offer_id, datetime.now(UTC)):
        raise HTTPException(409, "That deal does not hold this slot")
    slot = vault_overview.vault_slot(conn, org.id, slot_id, media_base)
    if slot is None:
        raise HTTPException(404, f"Unknown slot: {slot_id}")
    return slot
