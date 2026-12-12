"""Productions: script upload, analysis and publishing to the Vault."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.sse import EventSourceResponse
from pydantic import TypeAdapter, ValidationError

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, strong_llm
from app.graphs import production as production_graph
from app.models.schemas import (
    CastMemberInput,
    ProductionAnalysis,
    ProductionAnalyzeEvent,
    ProductionCreated,
    ProductionType,
    PublishResult,
)
from app.services import pdf, productions, slots
from app.services.llm import ModelClient
from app.services.scenes import ScriptFileError, script_text

router = APIRouter(tags=["productions"])

_CAST = TypeAdapter(list[CastMemberInput])


@router.post("/productions", status_code=201, response_model=ProductionCreated)
def create_production(
    org: CurrentOrg,
    conn: Db,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()],
    type: Annotated[ProductionType, Form()],
    budget_eur: Annotated[float, Form(gt=0, allow_inf_nan=False)],
    entity_id: Annotated[int | None, Form()] = None,
    cast: Annotated[str, Form(description="JSON list of CastMemberInput")] = "[]",
) -> ProductionCreated:
    """Multipart: the script as a PDF or a UTF-8 text file, saved for the organization with its
    extracted text. Errors: 413 over 10 MB, 415 for a file that is neither a readable PDF nor
    UTF-8 text, 422 for a file with no text, an invalid `cast`, or an entity or cast creator
    outside the organization (then nothing is saved)."""
    try:
        members = _CAST.validate_json(cast)
    except ValidationError:
        raise HTTPException(422, "cast must be a JSON list of CastMemberInput") from None
    try:
        text = script_text(file.file.read(pdf.MAX_PDF_BYTES + 1))
    except ScriptFileError as error:
        raise HTTPException(error.status, error.message) from None
    try:
        production_id = productions.create_production(
            conn,
            org.id,
            title=title,
            type=type,
            budget_eur=budget_eur,
            entity_id=entity_id,
            cast=members,
            raw_text=text,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return ProductionCreated(production_id=production_id)


@router.get("/productions/{production_id}", response_model=ProductionAnalysis)
def get_production(
    production_id: int, org: CurrentOrg, conn: Db, request: Request
) -> ProductionAnalysis:
    """The production with its saved scenes, slots and budget recovery. Before the first
    analysis `scenes` and `slots` are empty. 404 for another organization's production."""
    analysis = slots.get_analysis(conn, org.id, production_id, str(request.base_url))
    if analysis is None:
        raise HTTPException(404, f"Unknown production: {production_id}")
    return analysis


@router.post("/productions/{production_id}/publish", response_model=PublishResult)
def publish_production(production_id: int, org: CurrentOrg, conn: Db) -> PublishResult:
    """Publishes the approved slots to the Vault and returns their IDs. Draft, rejected and
    unsafe slots stay where they are; a second call returns no IDs. 404 for another
    organization's production."""
    published = slots.publish_production(conn, org.id, production_id)
    if published is None:
        raise HTTPException(404, f"Unknown production: {production_id}")
    return PublishResult(published_slot_ids=published)


def org_production(production_id: int, org: CurrentOrg, conn: Db) -> int:
    """The production's ID once it is known to belong to the organization; 404 otherwise,
    before a stream starts."""
    if productions.get_production(conn, org.id, production_id) is None:
        raise HTTPException(404, f"Unknown production: {production_id}")
    return production_id


@router.post("/productions/{production_id}/analyze", response_class=EventSourceResponse)
async def analyze_production(
    org: CurrentOrg,
    production_id: Annotated[int, Depends(org_production)],
    llm: Annotated[ModelClient, Depends(fast_llm)],
    strong: Annotated[ModelClient, Depends(strong_llm)],
    request: Request,
) -> AsyncIterator[ProductionAnalyzeEvent]:
    """SSE: one event per step (split_scenes, detect_opportunities, price_slots,
    cast_conflict_check, sponsor_match, generate_rewrites, place_internal, save_slots); an
    `error` event ends the stream. The last `done` event carries the production ID in
    `result_id` and the full analysis in `result`. 404 before the stream for an unknown or
    another organization's production."""
    async for event in production_graph.run_analyze(
        org.id,
        production_id,
        client=llm,
        strong=strong,
        today=creators_api.today(),
        media_base=str(request.base_url),
    ):
        yield event
