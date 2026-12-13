"""Market Radar: the scan re-clusters the org's evidence ledger into campaigns and
opportunities, and the feed reads them. An opportunity builds a counter-campaign offer (#34).
Cooldowns list roster creators who are free to pitch again soon (#35). Future Stars ranks
outside creators by momentum and brand safety (#96); its discovery finds new Romanian creators
as prospects."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, index_deps, llm_http_errors
from app.config import load_pricing
from app.graphs import radar
from app.models.schemas import (
    AdWallItem,
    Campaign,
    CheckImport,
    CheckQueue,
    Cooldown,
    FutureStars,
    LeadConfirmRequest,
    LeadDismissRequest,
    Opportunity,
    Prospect,
    ProspectDiscovery,
    ProspectStatus,
    RadarLead,
    RunEvent,
    ScanCounts,
    ShortlistRequest,
)
from app.services import future_stars, prospect_checks, prospects
from app.services import radar as radar_store
from app.services.ad_wall import list_ad_wall
from app.services.creators import expiring_cooldowns
from app.services.future_stars import load_future_stars
from app.services.indexing import IndexDeps
from app.services.llm import ModelClient
from app.services.radar_leads import (
    LeadNotFoundError,
    confirm_leads,
    dismiss_leads,
    list_leads,
)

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


@router.get("/radar/leads", response_model=list[RadarLead])
def list_radar_leads(org: CurrentOrg, conn: Db, request: Request) -> list[RadarLead]:
    """Unconfirmed leads: watchlist creators' suspected ads with no paid label, per brand,
    newest first (#114). A creator's stories for the brand on one day are one row (#161).
    They never reach the audit, Build or a pitch until a rep confirms them."""
    return list_leads(conn, org.id, creators_api.today(), str(request.base_url), load_pricing())


LEAD_NOT_FOUND = "Lead not found"


@router.post("/radar/leads/confirm", status_code=204)
def confirm_radar_leads(body: LeadConfirmRequest, org: CurrentOrg, conn: Db) -> None:
    """Writes the lead's items to the ledger as paid ads by the rep, with the note; the next
    scan clusters them into a campaign (#161). 404, and nothing written, when an item is not
    a current lead of the org."""
    try:
        confirm_leads(conn, org.id, body.content_item_ids, body.note)
    except LeadNotFoundError:
        raise HTTPException(404, LEAD_NOT_FOUND) from None


@router.post("/radar/leads/dismiss", status_code=204)
def dismiss_radar_leads(body: LeadDismissRequest, org: CurrentOrg, conn: Db) -> None:
    """Hides the lead's items, also after a re-import (#161). 404, and nothing written, when
    an item is not a current lead of the org."""
    try:
        dismiss_leads(conn, org.id, body.content_item_ids)
    except LeadNotFoundError:
        raise HTTPException(404, LEAD_NOT_FOUND) from None


@router.get("/radar/ads-this-week", response_model=list[AdWallItem])
def list_ads_this_week(org: CurrentOrg, conn: Db, request: Request) -> list[AdWallItem]:
    """Every outside creator's paid post and story of the last 7 days (today included),
    newest first, with the current campaign that holds it (#165). Read only."""
    return list_ad_wall(conn, org.id, creators_api.today(), str(request.base_url))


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


# --- Future Stars discovery ----------------------------------------------------------------

PROSPECT_NOT_FOUND = "Prospect not found"


@router.post("/radar/future-stars/discover", response_model=ProspectDiscovery)
def discover_prospects(
    org: CurrentOrg, conn: Db, deps: Annotated[IndexDeps, Depends(index_deps)]
) -> ProspectDiscovery:
    """Searches TikTok, YouTube and Influencers.club (fastest-growing Romanian creators) for new
    creators and records them as prospects. `notes` says which source or seed was skipped and
    why, and how many Influencers.club credits are left."""
    return prospects.discover_prospects(
        conn,
        org.id,
        deps.youtube,
        deps.tiktok_token,
        deps.http,
        creators_api.today(),
        ic_key=deps.influencers_club_key,
    )


@router.get("/radar/future-stars/prospects", response_model=list[Prospect])
def list_prospects(
    org: CurrentOrg, conn: Db, status: ProspectStatus | None = None
) -> list[Prospect]:
    """The org's prospects: most reasons first, then the newest."""
    return prospects.list_prospects(conn, org.id, status)


@router.post("/radar/future-stars/prospects/{prospect_id}/shortlist", response_model=Prospect)
def shortlist_prospect(
    prospect_id: int, body: ShortlistRequest, org: CurrentOrg, conn: Db
) -> Prospect:
    """Marks a prospect to contact first, with an optional note. 404 when it is not found."""
    result = prospects.set_status(conn, org.id, prospect_id, "shortlisted", body.note)
    if result is None:
        raise HTTPException(404, PROSPECT_NOT_FOUND)
    return result


@router.post("/radar/future-stars/prospects/{prospect_id}/dismiss", response_model=Prospect)
def dismiss_prospect(prospect_id: int, org: CurrentOrg, conn: Db) -> Prospect:
    """Hides a prospect; discovery never brings it back. 404 when it is not found."""
    result = prospects.set_status(conn, org.id, prospect_id, "dismissed")
    if result is None:
        raise HTTPException(404, PROSPECT_NOT_FOUND)
    return result


@router.post("/radar/future-stars/checks/queue", response_model=CheckQueue)
def prepare_profile_checks(org: CurrentOrg, conn: Db) -> CheckQueue:
    """Writes the next prospects for the Chrome profile check session to the organisation's
    `imports/chrome/prospect_checks/<org id>/queue.json` and returns them: the first ones in list
    order that are not dismissed and not checked yet. Overwrites the file."""
    return prospect_checks.write_queue(conn, org.id, datetime.now(UTC))


@router.post("/radar/future-stars/checks/import", response_model=CheckImport)
def import_profile_checks(org: CurrentOrg, conn: Db) -> CheckImport:
    """Loads the check files the Chrome session wrote. A newer check replaces an older one;
    a file that does not fit is skipped, and `warnings` says why."""
    return prospect_checks.import_checks(conn, org.id)
