"""Offers (the Deal Room). Stub until the inbound graph lands."""

from fastapi import APIRouter

from app.api.mocks import mock
from app.models.schemas import Offer

router = APIRouter(tags=["offers"])


@router.get("/offers/{offer_id}", response_model=Offer)
def get_offer(offer_id: int) -> Offer:
    return mock("offer", Offer)
