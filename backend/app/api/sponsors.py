"""The sponsor catalog of the organization in `X-Org-Id`, and the sponsor suggestion."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.deps import CurrentOrg, fast_llm, llm_http_errors
from app.api.mocks import mock, mock_list
from app.models.schemas import (
    CompetitorExpansion,
    ImportCounts,
    Sponsor,
    SponsorCreate,
    SponsorSuggestRequest,
    SponsorUpdate,
)
from app.services import orgs
from app.services.llm import ModelClient

router = APIRouter(tags=["sponsors"])


@router.post("/sponsors/suggest", response_model=CompetitorExpansion)
def suggest_sponsor(
    body: SponsorSuggestRequest,
    org: CurrentOrg,
    llm: Annotated[ModelClient, Depends(fast_llm)],
) -> CompetitorExpansion:
    """The model's catalog entry for a brand, for the user to edit before saving."""
    if not body.brand.strip():
        raise HTTPException(422, "Type a brand name")
    with llm_http_errors():
        return orgs.suggest_sponsor(body.brand, client=llm)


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
