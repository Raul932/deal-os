"""Market Radar storage: a scan's campaigns and opportunities, saved with IDs that survive a
re-scan, and the feed the radar endpoints read."""

from dataclasses import dataclass, field
from datetime import date

from app.models.schemas import BudgetTier, CampaignCreator


@dataclass
class CampaignDraft:
    """A campaign found by a scan, before it is saved."""

    brand: str
    category: str
    creators: list[CampaignCreator]  # ordered by views desc, then name
    first_seen: date
    last_seen: date
    total_views: int
    est_spend_eur: float
    exposure_ids: list[int]  # sorted
    angle_summary: str = ""
    key_messages: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class OpportunityDraft:
    """A competitor of a campaign brand, scored, before it is saved."""

    campaign_index: int  # index into the scan's list of CampaignDraft
    brand: str
    category: str
    is_active: bool
    budget_tier: BudgetTier
    score: float
    why_now: str
    est_budget_eur: float
    campaign_brand_is_partner: bool
