"""The watchlist: outside creators found by YouTube trending in Romania and by Chrome paid-post
files, each with a reason and an evidence link. Discover finds and ranks candidates and promotes
the strongest; promoted creators are indexed in the background."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.api.deps import CurrentOrg, Db, index_deps
from app.config import load_pricing
from app.models.schemas import WatchCandidate, WatchDiscovery, WatchStatus
from app.services.indexing import IndexDeps, fail_handleless, index_creators, needs_index
from app.services.watchlist import (
    MissingReasonError,
    RosterClashError,
    dismiss_candidate,
    list_candidates,
    watch_candidate,
)
from app.services.watchlist import discover as run_discovery

router = APIRouter(tags=["watchlist"])
Deps = Annotated[IndexDeps, Depends(index_deps)]
NOT_FOUND = "Candidate not found"


def today() -> date:
    """The day of the trending chart and of each reason. Tests replace it."""
    return date.today()


@router.post("/watchlist/discover", response_model=WatchDiscovery)
def discover_watchlist(
    conn: Db, org: CurrentOrg, background: BackgroundTasks, deps: Deps
) -> WatchDiscovery:
    """Reads both sources, records candidates and promotes the strongest until the org watches
    `watchlist_auto_promote` of them. `notes` says what was skipped and why."""
    pricing = load_pricing()
    result, queue = run_discovery(
        conn,
        org.id,
        deps.youtube,
        today(),
        pricing.watchlist_auto_promote,
        trending_results=pricing.watchlist_trending_results,
    )
    if queue:
        background.add_task(index_creators, org.id, queue, deps)
    return result


@router.get("/watchlist/candidates", response_model=list[WatchCandidate])
def list_watch_candidates(
    conn: Db, org: CurrentOrg, status: WatchStatus | None = None
) -> list[WatchCandidate]:
    """Strongest first: the most reasons, then the newest evidence."""
    return list_candidates(conn, org.id, status)


@router.post("/watchlist/candidates/{candidate_id}/watch", response_model=WatchCandidate)
def promote_watch_candidate(
    candidate_id: int, conn: Db, org: CurrentOrg, background: BackgroundTasks, deps: Deps
) -> WatchCandidate:
    """Creates the outside creator (or links one with the same name) and indexes it. 422 when
    the candidate has no paid post (trending alone never promotes), 409 when it is a roster
    creator."""
    try:
        result = watch_candidate(conn, org.id, candidate_id)
    except MissingReasonError:
        raise HTTPException(422, "This candidate has no paid post with evidence") from None
    except RosterClashError as error:
        raise HTTPException(409, f"{error.args[0]} is on the roster") from None
    if result is None:
        raise HTTPException(404, NOT_FOUND)
    candidate, creator_id = result
    if creator_id is not None:
        fail_handleless(conn, org.id, [creator_id])
    queue = needs_index(conn, org.id, [creator_id]) if creator_id is not None else []
    if queue:
        background.add_task(index_creators, org.id, queue, deps)
    return candidate


@router.post("/watchlist/candidates/{candidate_id}/dismiss", response_model=WatchCandidate)
def dismiss_watch_candidate(candidate_id: int, conn: Db, org: CurrentOrg) -> WatchCandidate:
    """Discovery keeps refreshing a dismissed candidate's reasons but never promotes it."""
    candidate = dismiss_candidate(conn, org.id, candidate_id)
    if candidate is None:
        raise HTTPException(404, NOT_FOUND)
    return candidate
