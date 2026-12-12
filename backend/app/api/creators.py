"""Creators: roster and watchlist. Listing and profiles are real; create, import and reindex
are stubs until #52."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from app.api.deps import CurrentOrg, Db
from app.api.mocks import mock
from app.models.schemas import CreatorCreate, CreatorProfile, CreatorSummary, ImportCounts
from app.services.creators import get_creator_profile, list_creator_summaries

router = APIRouter(tags=["creators"])


def today() -> date:
    """Cooldowns count days from here. Tests replace it."""
    return date.today()


@router.get("/creators", response_model=list[CreatorSummary])
def list_creators(conn: Db, org: CurrentOrg, is_roster: bool | None = None) -> list[CreatorSummary]:
    return list_creator_summaries(conn, org.id, is_roster, today())


@router.post("/creators", status_code=201, response_model=CreatorSummary)
def create_creator(body: CreatorCreate) -> CreatorSummary:
    return mock("creator", CreatorSummary)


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
