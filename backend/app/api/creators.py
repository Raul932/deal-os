"""Creators: roster and watchlist. Stub until #52."""

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from app.api.mocks import mock, mock_list
from app.models.schemas import CreatorCreate, CreatorProfile, CreatorSummary, ImportCounts

router = APIRouter(tags=["creators"])


@router.get("/creators", response_model=list[CreatorSummary])
def list_creators(is_roster: bool | None = None) -> list[CreatorSummary]:
    return mock_list("creators", CreatorSummary)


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
def get_creator(creator_id: int) -> CreatorProfile:
    return mock("creator_profile", CreatorProfile)
