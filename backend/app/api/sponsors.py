"""The sponsor catalog. Stub until #51."""

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from app.api.mocks import mock, mock_list
from app.models.schemas import (
    CompetitorExpansion,
    ImportCounts,
    Sponsor,
    SponsorCreate,
    SponsorSuggestRequest,
    SponsorUpdate,
)

router = APIRouter(tags=["sponsors"])


@router.post("/sponsors/suggest", response_model=CompetitorExpansion)
def suggest_sponsor(body: SponsorSuggestRequest) -> CompetitorExpansion:
    return mock("sponsor_suggestion", CompetitorExpansion)


@router.get("/sponsors", response_model=list[Sponsor])
def list_sponsors() -> list[Sponsor]:
    return mock_list("sponsors", Sponsor)


@router.post("/sponsors", status_code=201, response_model=Sponsor)
def create_sponsor(body: SponsorCreate) -> Sponsor:
    return mock("sponsor", Sponsor)


@router.post("/sponsors/import", response_model=ImportCounts)
def import_sponsors(file: Annotated[UploadFile, File()]) -> ImportCounts:
    return mock("import_counts", ImportCounts)


@router.patch("/sponsors/{sponsor_id}", response_model=Sponsor)
def update_sponsor(sponsor_id: int, body: SponsorUpdate) -> Sponsor:
    return mock("sponsor", Sponsor)


@router.delete("/sponsors/{sponsor_id}", status_code=204)
def delete_sponsor(sponsor_id: int) -> None:
    return None
