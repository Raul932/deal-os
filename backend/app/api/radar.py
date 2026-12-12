"""Market Radar. Stub until the radar graph lands."""

from fastapi import APIRouter

from app.api.mocks import mock, mock_list
from app.models.schemas import Campaign, Cooldown, Opportunity, ScanCounts

router = APIRouter(tags=["radar"])


@router.post("/radar/scan", response_model=ScanCounts)
def scan_radar() -> ScanCounts:
    return mock("scan_counts", ScanCounts)


@router.get("/radar/campaigns", response_model=list[Campaign])
def list_campaigns() -> list[Campaign]:
    return mock_list("campaigns", Campaign)


@router.get("/radar/opportunities", response_model=list[Opportunity])
def list_opportunities() -> list[Opportunity]:
    return mock_list("opportunities", Opportunity)


@router.get("/radar/cooldowns", response_model=list[Cooldown])
def list_cooldowns() -> list[Cooldown]:
    return mock_list("cooldowns", Cooldown)
