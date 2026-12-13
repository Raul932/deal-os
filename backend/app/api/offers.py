"""Offers (the Deal Room): the deal history and one offer, read and changed inside the
caller's organization."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import ContractDraft, Offer, OfferPatch, OfferSummary
from app.services import contract, offers

router = APIRouter(tags=["offers"])


@router.get("/offers", response_model=list[OfferSummary])
def list_offers(org: CurrentOrg, conn: Db, archived: bool = False) -> list[OfferSummary]:
    """Live offers newest first, runs of the same brief folded into one row; with
    `archived=true` the archived ones, not folded."""
    return offers.list_offers(conn, org.id, archived=archived)


@router.get("/offers/{offer_id}", response_model=Offer)
def get_offer(offer_id: int, org: CurrentOrg, conn: Db) -> Offer:
    offer = offers.get_offer(conn, org.id, offer_id)
    if offer is None:
        raise HTTPException(404, f"Unknown offer: {offer_id}")
    return offer


@router.get("/offers/{offer_id}/contract", response_model=ContractDraft)
def get_contract_draft(offer_id: int, org: CurrentOrg, conn: Db) -> ContractDraft:
    """The deal's contract draft (#131), built from the saved offer: its total is the deal
    page's. 404 outside the organization."""
    offer = offers.get_offer(conn, org.id, offer_id)
    if offer is None:
        raise HTTPException(404, f"Unknown offer: {offer_id}")
    return contract.contract_draft(offer, org.name)


@router.patch("/offers/{offer_id}", response_model=Offer)
def update_offer(offer_id: int, patch: OfferPatch, org: CurrentOrg, conn: Db) -> Offer:
    """Sets the status, replaces the saved edits, or archives / restores every run of the
    offer's brief. 422 for an edit the offer cannot take; nothing is saved then."""
    try:
        offer = offers.update_offer(conn, org.id, offer_id, patch, datetime.now(UTC))
    except offers.EditError as error:
        raise HTTPException(422, str(error)) from error
    if offer is None:
        raise HTTPException(404, f"Unknown offer: {offer_id}")
    return offer
