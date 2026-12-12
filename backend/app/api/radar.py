"""Market Radar: the scan re-clusters the org's evidence ledger into campaigns and
opportunities, and the feed reads them. An opportunity builds a counter-campaign offer (#34).
Cooldowns list roster creators who are free to pitch again soon (#35). Future Stars ranks
outside creators by momentum and brand safety (#96)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, llm_http_errors
from app.api.mocks import mock_list
from app.graphs import radar
from app.models.schemas import (
    Campaign,
    Cooldown,
    FutureStars,
    Opportunity,
    Prospect,
    ProspectDiscovery,
    ProspectStatus,
    RunEvent,
    ScanCounts,
    ShortlistRequest,
)
from app.services import future_stars
from app.services import radar as radar_store
from app.services.creators import expiring_cooldowns
from app.services.future_stars import load_future_stars
from app.services.llm import ModelClient

router = APIRouter(tags=["radar"])


@router.post("/radar/scan", response_model=ScanCounts)
def scan_radar(org: CurrentOrg, llm: Annotated[ModelClient, Depends(fast_llm)]) -> ScanCounts:
    """Re-clusters the org's paid exposures and replaces its campaigns and opportunities.
    503 without an LLM key or on a demo-mode cache miss, 502 on another LLM error."""
    with llm_http_errors():
        return radar.run_scan(org.id, creators_api.today(), llm)


@router.get("/radar/campaigns", response_model=list[Campaign])
def list_campaigns(org: CurrentOrg, conn: Db, request: Request) -> list[Campaign]:
    return radar_store.list_campaigns(conn, org.id, str(request.base_url))


@router.get("/radar/opportunities", response_model=list[Opportunity])
def list_opportunities(org: CurrentOrg, conn: Db) -> list[Opportunity]:
    return radar_store.list_opportunities(conn, org.id)


@router.get("/radar/cooldowns", response_model=list[Cooldown])
def list_cooldowns(org: CurrentOrg, conn: Db) -> list[Cooldown]:
    """Roster creators whose last paid exposure plus the brand's cooldown ends in the next
    30 days (today included), soonest first."""
    return expiring_cooldowns(conn, org.id, creators_api.today())


def current_opportunity(opportunity_id: int, org: CurrentOrg, conn: Db) -> Opportunity:
    """The org's opportunity on a current campaign; 404 otherwise, before any event is sent."""
    opportunity = radar_store.get_opportunity(conn, org.id, opportunity_id)
    if opportunity is None:
        raise HTTPException(404, "Opportunity not found")
    return opportunity


@router.post("/radar/opportunities/{opportunity_id}/build", response_class=EventSourceResponse)
async def build_counter_campaign(
    opportunity: Annotated[Opportunity, Depends(current_opportunity)],
    org: CurrentOrg,
    request: Request,
    llm: Annotated[ModelClient, Depends(fast_llm)],
) -> AsyncIterator[RunEvent]:
    """SSE: builds the counter-campaign offer; the last event carries its ID in `result_id`."""
    # The inbound run on a synthetic brief for the opportunity's brand, with every creator of
    # the rival campaign hard-blocked. The docstring above is the contract's description.
    events = radar.run_counter_campaign(
        org.id, opportunity.id, creators_api.today(), str(request.base_url), llm
    )
    async for event in events:
        yield event


@router.get("/radar/future-stars", response_model=FutureStars)
def get_future_stars(org: CurrentOrg, conn: Db) -> FutureStars:
    """The org's last Future Stars run; empty lists and `ran_at: null` before the first."""
    return load_future_stars(conn, org.id)


@router.post("/radar/future-stars/run", response_model=FutureStars)
def run_future_stars(
    org: CurrentOrg, conn: Db, llm: Annotated[ModelClient, Depends(fast_llm)]
) -> FutureStars:
    """Ranks the org's outside creators by momentum, rates each for brand safety with evidence
    and replaces the stored run. A `no` creator is never in `recommended`. 503 without an LLM
    key or on a demo-mode cache miss, 502 on another LLM error."""
    with llm_http_errors():
        return future_stars.run_future_stars(
            conn, org.id, creators_api.today(), datetime.now(UTC), llm
        )


# --- Future Stars discovery (stubs until the discovery run lands) -------------------------


def _stub_prospects() -> list[Prospect]:
    return mock_list("star_prospects", Prospect)


@router.post("/radar/future-stars/discover", response_model=ProspectDiscovery)
def discover_prospects(org: CurrentOrg) -> ProspectDiscovery:
    """Searches TikTok and YouTube for new Romanian creators and records them as prospects."""
    return ProspectDiscovery(
        new_prospects=0, seen_again=0, skipped_known=0, notes=[], prospects=_stub_prospects()
    )


@router.get("/radar/future-stars/prospects", response_model=list[Prospect])
def list_prospects(org: CurrentOrg, status: ProspectStatus | None = None) -> list[Prospect]:
    """The org's prospects: most reasons first, then the newest."""
    return _stub_prospects()


@router.post("/radar/future-stars/prospects/{prospect_id}/shortlist", response_model=Prospect)
def shortlist_prospect(prospect_id: int, body: ShortlistRequest, org: CurrentOrg) -> Prospect:
    """Marks a prospect to contact first, with an optional note. 404 when it is not found."""
    return _stub_prospects()[0]


@router.post("/radar/future-stars/prospects/{prospect_id}/dismiss", response_model=Prospect)
def dismiss_prospect(prospect_id: int, org: CurrentOrg) -> Prospect:
    """Hides a prospect; discovery never brings it back. 404 when it is not found."""
    return _stub_prospects()[0]
