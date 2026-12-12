"""The organization's default price multipliers (#117), edited in Setup."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import PricingRules, PricingRulesView
from app.services.creator_pricing import pricing_rules_view, set_pricing_rules

router = APIRouter(tags=["pricing-rules"])


@router.get("/pricing-rules", response_model=PricingRulesView)
def get_pricing_rules(org: CurrentOrg, conn: Db) -> PricingRulesView:
    return pricing_rules_view(conn, org.id)


@router.put("/pricing-rules", response_model=PricingRulesView)
def save_pricing_rules(body: PricingRules, org: CurrentOrg, conn: Db) -> PricingRulesView:
    """Saves the rules. 422 for an unknown category or a multiplier outside 0.01 to 10."""
    try:
        set_pricing_rules(conn, org.id, body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return pricing_rules_view(conn, org.id)
