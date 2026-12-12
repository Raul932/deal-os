"""Pitch emails to a brand, from a saved offer or a Radar campaign (#35). The strong model
writes the words and the backend injects every number from the source (AC-10). The route
only returns text: nothing in the backend sends a pitch, a person does."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import CurrentOrg, Db, llm_http_errors, strong_llm
from app.models.schemas import PitchEmail, PitchRequest
from app.services.brand_contacts import best_contact
from app.services.llm import ModelClient
from app.services.offers import get_offer
from app.services.pitches import (
    PitchSource,
    campaign_source,
    generate_pitch,
    offer_source,
    same_brand_source,
    with_notice,
)
from app.services.radar import campaign_opportunity, get_campaign

router = APIRouter(tags=["pitches"])


@router.post("/pitches", response_model=PitchEmail)
def create_pitch(
    body: PitchRequest,
    org: CurrentOrg,
    conn: Db,
    request: Request,
    llm: Annotated[ModelClient, Depends(strong_llm)],
) -> PitchEmail:
    """A pitch for exactly one of `offer_id` or `campaign_id`. A campaign is pitched to
    `brand`, or else to its best-scoring opportunity. 404 for another org's offer or campaign;
    503 without an LLM key, 502 when the model's draft fails twice."""
    if body.production_id is not None:
        raise HTTPException(422, "Production pitches arrive in Phase 5")
    if (body.offer_id is None) == (body.campaign_id is None):
        raise HTTPException(422, "Send offer_id or campaign_id")
    media_base = str(request.base_url)
    source: PitchSource
    if body.offer_id is not None:
        offer = get_offer(conn, org.id, body.offer_id)
        if offer is None:
            raise HTTPException(404, "Offer not found")
        campaign = (
            get_campaign(conn, org.id, offer.source_campaign_id, media_base, include_past=True)
            if offer.source_campaign_id is not None
            else None
        )
        source = offer_source(offer, org.name, campaign)
        brand = offer.brand
    else:
        assert body.campaign_id is not None
        campaign = get_campaign(conn, org.id, body.campaign_id, media_base)
        if campaign is None:
            raise HTTPException(404, "Campaign not found")
        opportunity = campaign_opportunity(conn, org.id, campaign.id, body.brand)
        brand = body.brand or (opportunity.brand if opportunity else None)
        if brand is None:
            raise HTTPException(422, "brand is required: the campaign has no opportunity")
        if opportunity is not None and opportunity.kind == "same_brand":
            source = same_brand_source(campaign, opportunity, org.name)
        else:
            source = campaign_source(campaign, brand, opportunity, org.name)
    with llm_http_errors():
        pitch = generate_pitch(source, llm)
    return with_notice(pitch, best_contact(conn, org.id, brand))
