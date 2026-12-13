"""The outreach log (#160): the pitch modal logs each copy or form open, and the Radar card
and the offer page show when the brand was last contacted."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import BrandOutreach, OutreachCreate
from app.services.brand_outreach import latest_outreach, log_outreach

router = APIRouter(tags=["radar"])


@router.post("/brand-outreach", status_code=201, response_model=BrandOutreach)
def create_brand_outreach(body: OutreachCreate, org: CurrentOrg, conn: Db) -> BrandOutreach:
    outreach = log_outreach(conn, org.id, body, datetime.now(UTC))
    if outreach is None:
        raise HTTPException(404, "Contact, offer or campaign not found")
    return outreach


@router.get("/brand-outreach/latest", response_model=BrandOutreach | None)
def get_latest_brand_outreach(brand: str, org: CurrentOrg, conn: Db) -> BrandOutreach | None:
    return latest_outreach(conn, org.id, brand)
