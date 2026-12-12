"""Creators: roster and watchlist. A creator added here is saved `pending` and indexed in the
background (posts, metrics, Layer 1); `GET /creators` shows its status."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile

from app.api.deps import CurrentOrg, Db, index_deps, youtube_http_errors
from app.api.mocks import mock
from app.models.schemas import CreatorCreate, CreatorProfile, CreatorSummary, ImportCounts
from app.services.creators import get_creator_profile, list_creator_summaries
from app.services.indexing import IndexDeps, index_creators
from app.services.orgs import (
    CreatorExistsError,
    EntityNotFoundError,
    HandleNotFoundError,
    NoHandleError,
)
from app.services.orgs import create_creator as save_creator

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
    background.add_task(index_creators, org.id, [creator.id], deps)
    return creator


# Declared before /creators/{creator_id} so "import" is never read as an ID.
@router.post("/creators/import", response_model=ImportCounts)
def import_creators(file: Annotated[UploadFile, File()]) -> ImportCounts:
    return mock("import_counts", ImportCounts)


@router.post("/creators/{creator_id}/reindex", response_model=CreatorSummary)
def reindex_creator(creator_id: int) -> CreatorSummary:
    return mock("creator", CreatorSummary)


@router.get("/creators/{creator_id}", response_model=CreatorProfile)
def get_creator(creator_id: int, request: Request, conn: Db, org: CurrentOrg) -> CreatorProfile:
    profile = get_creator_profile(conn, org.id, creator_id, str(request.base_url), today())
    if profile is None:
        raise HTTPException(404, "Creator not found")
    return profile
