"""The sponsor catalog of the organization in `X-Org-Id`, and the sponsor suggestion. Every
catalog write reruns Layer 1 over the org's stored posts before it returns, so the evidence
ledger matches the catalog."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.api.deps import CurrentOrg, Db, csv_text, fast_llm, llm_http_errors
from app.models.schemas import (
    CompetitorExpansion,
    ImportCounts,
    Sponsor,
    SponsorCreate,
    SponsorSuggestRequest,
    SponsorUpdate,
)
from app.services import orgs
from app.services.ledger import redetect_org
from app.services.llm import ModelClient
from app.services.orgs import add_sponsor

router = APIRouter(tags=["sponsors"])


@router.post("/sponsors/suggest", response_model=CompetitorExpansion)
def suggest_sponsor(
    body: SponsorSuggestRequest,
    org: CurrentOrg,
    llm: Annotated[ModelClient, Depends(fast_llm)],
) -> CompetitorExpansion:
    # The model's catalog entry for a brand, for the user to edit before saving.
    if not body.brand.strip():
        raise HTTPException(422, "Type a brand name")
    with llm_http_errors():
        return orgs.suggest_sponsor(body.brand, client=llm)


@router.get("/sponsors", response_model=list[Sponsor])
def list_sponsors(org: CurrentOrg, conn: Db, include_market: bool = False) -> list[Sponsor]:
    """The roster's sponsors: added by hand, or paid for by a roster creator (#182).
    `include_market` adds the market brands, for the screens that look a brand up."""
    return orgs.list_sponsors(conn, org.id, roster_only=not include_market)


@router.post("/sponsors", status_code=201, response_model=Sponsor)
def create_sponsor(body: SponsorCreate, org: CurrentOrg, conn: Db) -> Sponsor:
    if not body.brand.strip():
        raise HTTPException(422, "Type a brand name")
    claimed = [body.brand.strip(), *(n for n in body.name_variants if n.strip())]
    clash = orgs.sponsor_clash(conn, org.id, claimed)
    if clash is not None:
        # A market brand hidden from Setup is promoted to a roster sponsor (#182).
        found = orgs.find_sponsor(conn, org.id, clash)
        full = orgs.get_sponsor(conn, org.id, found.id) if found else None
        if (
            found is None
            or full is None
            or full.is_roster_sponsor
            or orgs.fold(body.brand) != orgs.fold(found.brand)
        ):
            raise HTTPException(409, f"{clash} is already in the catalog")
        other = orgs.sponsor_clash(conn, org.id, claimed, exclude_id=found.id)
        if other is not None:
            raise HTTPException(409, f"{other} is already in the catalog")
        body = body.model_copy(update={"brand": found.brand})
    with _category_errors():
        sponsor, _ = add_sponsor(conn, org.id, body, by_user=True)
    redetect_org(conn, org.id)
    return sponsor


@router.post("/sponsors/import", response_model=ImportCounts)
def import_sponsors(file: Annotated[UploadFile, File()], org: CurrentOrg, conn: Db) -> ImportCounts:
    """Seed columns (`backend/seed/brands.csv`). A row with an unknown category is skipped and
    reported. Layer 1 reruns once if anything was saved."""
    try:
        counts = orgs.import_sponsors_csv(conn, org.id, csv_text(file), by_user=True)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if counts.created or counts.updated:
        redetect_org(conn, org.id)
    return counts


@router.patch("/sponsors/{sponsor_id}", response_model=Sponsor)
def update_sponsor(sponsor_id: int, body: SponsorUpdate, org: CurrentOrg, conn: Db) -> Sponsor:
    if body.brand is not None and not body.brand.strip():
        raise HTTPException(422, "Type a brand name")
    try:
        with _category_errors():
            sponsor = orgs.update_sponsor(conn, org.id, sponsor_id, body)
    except orgs.SponsorExistsError as error:
        raise HTTPException(409, f"{error.args[0]} is already in the catalog") from None
    if sponsor is None:
        raise HTTPException(404, "Sponsor not found")
    redetect_org(conn, org.id)
    return sponsor


@router.delete("/sponsors/{sponsor_id}", status_code=204)
def delete_sponsor(sponsor_id: int, org: CurrentOrg, conn: Db) -> Response:
    if not orgs.delete_sponsor(conn, org.id, sponsor_id):
        raise HTTPException(404, "Sponsor not found")
    redetect_org(conn, org.id)
    return Response(status_code=204)


@contextmanager
def _category_errors() -> Generator[None]:
    try:
        yield
    except orgs.UnknownCategoryError as error:
        raise HTTPException(422, f"Unknown category: {error.args[0]}") from None
