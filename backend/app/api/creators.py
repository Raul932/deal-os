"""Creators: roster and watchlist. A creator added here is saved `pending` and indexed in the
background (posts, metrics, Layer 1); `GET /creators` shows its status."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile

from app.api.deps import CurrentOrg, Db, csv_text, index_deps, youtube_http_errors
from app.models.schemas import (
    CreatorCreate,
    CreatorPricing,
    CreatorPricingDraft,
    CreatorProfile,
    CreatorSummary,
    CreatorUpdate,
    ImportCounts,
)
from app.services.creator_pricing import preview_pricing
from app.services.creators import (
    NameTakenError,
    creator_summary,
    get_creator_profile,
    list_creator_summaries,
)
from app.services.creators import update_creator as save_creator_update
from app.services.indexing import (
    IndexDeps,
    claim,
    fail_handleless,
    index_creator,
    index_creators,
    needs_index,
    release,
)
from app.services.ingest import set_status
from app.services.orgs import (
    CreatorExistsError,
    EntityNotFoundError,
    HandleNotFoundError,
    NoHandleError,
    import_creator_rows,
)
from app.services.orgs import create_creator as save_creator
from app.services.watchlist import record_manual_reasons

router = APIRouter(tags=["creators"])
Deps = Annotated[IndexDeps, Depends(index_deps)]


def today() -> date:
    """Cooldowns count days from here. Tests replace it."""
    return date.today()


@router.get("/creators", response_model=list[CreatorSummary])
def list_creators(conn: Db, org: CurrentOrg, is_roster: bool | None = None) -> list[CreatorSummary]:
    return list_creator_summaries(conn, org.id, is_roster, today())


@router.post("/creators", status_code=201, response_model=CreatorSummary)
def create_creator(
    body: CreatorCreate, conn: Db, org: CurrentOrg, background: BackgroundTasks, deps: Deps
) -> CreatorSummary:
    """Resolves the YouTube handle, saves the creator `pending` and indexes it after the
    response is sent."""
    try:
        with youtube_http_errors():
            creator = save_creator(conn, org.id, body, deps.youtube)
    except CreatorExistsError as error:
        raise HTTPException(409, f"{error.args[0]} already exists") from None
    except EntityNotFoundError as error:
        raise HTTPException(422, f"Unknown own brand: {error.args[0]}") from None
    except NoHandleError:
        raise HTTPException(422, "Give a YouTube or TikTok handle") from None
    except HandleNotFoundError as error:
        raise HTTPException(422, f"No YouTube channel has the handle {error.args[0]}") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    record_manual_reasons(conn, org.id, [creator.id], today())
    background.add_task(index_creators, org.id, [creator.id], deps)
    return creator


# Declared before /creators/{creator_id} so "import" is never read as an ID.
@router.post("/creators/import", response_model=ImportCounts)
def import_creators(
    file: Annotated[UploadFile, File()],
    conn: Db,
    org: CurrentOrg,
    background: BackgroundTasks,
    deps: Deps,
) -> ImportCounts:
    """Seed columns (`backend/seed/creators.csv`). Handles are not resolved here: the rows it
    created or updated that are not ready and have a handle are indexed in the background,
    one at a time, and an unknown handle shows as `failed` on its creator."""
    try:
        counts, touched = import_creator_rows(conn, org.id, csv_text(file))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    record_manual_reasons(conn, org.id, touched, today())
    fail_handleless(conn, org.id, touched)
    queue = needs_index(conn, org.id, touched)
    if queue:
        background.add_task(index_creators, org.id, queue, deps)
    return counts


@router.post("/creators/{creator_id}/reindex", response_model=CreatorSummary)
def reindex_creator(
    creator_id: int, conn: Db, org: CurrentOrg, background: BackgroundTasks, deps: Deps
) -> CreatorSummary:
    """Sets the creator `pending` and indexes it again in the background, from any status.
    409 while a run for it is going."""
    row = conn.execute(
        "SELECT name FROM creators WHERE id = ? AND org_id = ?", (creator_id, org.id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Creator not found")
    if not claim(creator_id):
        raise HTTPException(409, f"{row['name']} is already indexing")
    try:
        set_status(conn, creator_id, "pending")
        summary = creator_summary(conn, creator_id, today())
    except BaseException:
        release(creator_id)
        raise
    background.add_task(index_creator, org.id, creator_id, deps)
    return summary


@router.get("/creators/{creator_id}", response_model=CreatorProfile)
def get_creator(creator_id: int, request: Request, conn: Db, org: CurrentOrg) -> CreatorProfile:
    profile = get_creator_profile(conn, org.id, creator_id, str(request.base_url), today())
    if profile is None:
        raise HTTPException(404, "Creator not found")
    return profile


@router.patch("/creators/{creator_id}", response_model=CreatorSummary)
def update_creator(
    creator_id: int, body: CreatorUpdate, conn: Db, org: CurrentOrg
) -> CreatorSummary:
    """Sets a creator's details (name, agency, roster) and pricing rules (base fee on or off,
    base fee, CPM, refused categories, own multipliers). Handles cannot change here."""
    try:
        creator = save_creator_update(conn, org.id, creator_id, body, today())
    except NameTakenError as error:
        raise HTTPException(409, f"{error.args[0]} already exists") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if creator is None:
        raise HTTPException(404, "Creator not found")
    return creator


@router.post("/creators/{creator_id}/pricing/preview", response_model=CreatorPricing)
def preview_creator_pricing(
    creator_id: int, body: CreatorPricingDraft, conn: Db, org: CurrentOrg
) -> CreatorPricing:
    """The prices that unsaved pricing rules would give, on the creator's stored views, for
    the pricing editor. Saves nothing."""
    try:
        pricing = preview_pricing(conn, org.id, creator_id, body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if pricing is None:
        raise HTTPException(404, "Creator not found")
    return pricing
