"""Offers (the Deal Room): an offer saved by a run, read inside the caller's organization."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import Offer
from app.services import offers

router = APIRouter(tags=["offers"])


@router.get("/offers/{offer_id}", response_model=Offer)
def get_offer(offer_id: int, org: CurrentOrg, conn: Db) -> Offer:
    offer = offers.get_offer(conn, org.id, offer_id)
    if offer is None:
        raise HTTPException(404, f"Unknown offer: {offer_id}")
    return offer
