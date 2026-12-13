"""Productions: script upload, the analysis as a background run, the organization's scripts,
their details and publishing to the Vault (#116)."""

import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from pydantic import TypeAdapter, ValidationError

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, image_gen, strong_llm
from app.models.schemas import (
    CastMemberInput,
    ProductionAnalysis,
    ProductionCreated,
    ProductionRun,
    ProductionSummary,
    ProductionType,
    ProductionUpdate,
    PublishResult,
    TypeSource,
)
from app.services import analysis_runs, pdf, productions, slots, vault_images, vault_overview
from app.services.images import ImageClient
from app.services.llm import ModelClient
from app.services.scenes import ScriptFileError, script_text

logger = logging.getLogger(__name__)
router = APIRouter(tags=["productions"])

_CAST = TypeAdapter(list[CastMemberInput])

ALREADY_RUNNING = "The analysis of this script is still running"
FastLlm = Annotated[ModelClient, Depends(fast_llm)]
StrongLlm = Annotated[ModelClient, Depends(strong_llm)]


def _known(conn: Db, org_id: int, production_id: int) -> None:
    if productions.production_row(conn, org_id, production_id) is None:
        raise HTTPException(404, f"Unknown production: {production_id}")


def _claim_idle(conn: Db, org_id: int, production_id: int) -> None:
    """Claims the production for a change that must not overlap a run: 409 while one runs
    (in this process, or saved as `analyzing`). The caller releases the claim or hands it to
    `_start`."""
    analysis_runs.fail_stalled(conn, production_id)
    if not analysis_runs.claim(production_id):
        raise HTTPException(409, ALREADY_RUNNING)
    row = productions.production_row(conn, org_id, production_id)
    if row is not None and row["analysis_status"] == "analyzing":
        analysis_runs.release(production_id)
        raise HTTPException(409, ALREADY_RUNNING)


def _start(
    conn: Db,
    background: BackgroundTasks,
    request: Request,
    org_id: int,
    production_id: int,
    *,
    llm: ModelClient,
    strong: ModelClient,
    refresh_approved: bool,
    begun: bool = False,
) -> None:
    """The caller holds the claim. Marks the run started (unless the insert already did) and
    runs it after the response; the runner releases the claim."""
    try:
        if not begun:
            analysis_runs.begin(conn, production_id, refresh_approved)
        elif refresh_approved:
            analysis_runs.begin(conn, production_id, True)
        background.add_task(
            analysis_runs.run_production,
            org_id,
            production_id,
            client=llm,
            strong=strong,
            today=creators_api.today(),
            media_base=str(request.base_url),
            refresh_approved=refresh_approved,
        )
    except BaseException:
        # The run will never start: don't leave the row `analyzing` with its claim held.
        analysis_runs.fail(conn, production_id, "The analysis could not be started")
        raise


@router.post("/productions", status_code=201, response_model=ProductionCreated)
def create_production(
    org: CurrentOrg,
    conn: Db,
    background: BackgroundTasks,
    request: Request,
    llm: FastLlm,
    strong: StrongLlm,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
    type: Annotated[ProductionType | None, Form()] = None,
    budget_eur: Annotated[float | None, Form(gt=0, allow_inf_nan=False)] = None,
    entity_id: Annotated[int | None, Form()] = None,
    cast: Annotated[str, Form(description="JSON list of CastMemberInput")] = "[]",
) -> ProductionCreated:
    """Multipart: the script as a PDF or a UTF-8 text file; every other field is optional.
    The title, the type and the maker are read from the script when not sent. The production
    is saved as `analyzing` and its analysis runs after the response: poll
    `GET /api/productions`. Errors: 413 over 10 MB, 415 for a file that is neither a readable
    PDF nor UTF-8 text, 422 for a file with no text, a budget not above 0, an invalid `cast`,
    or an entity or cast creator outside the organization (then nothing is saved)."""
    try:
        members = _CAST.validate_json(cast)
    except ValidationError:
        raise HTTPException(422, "cast must be a JSON list of CastMemberInput") from None
    try:
        text = script_text(file.file.read(pdf.MAX_PDF_BYTES + 1))
    except ScriptFileError as error:
        raise HTTPException(error.status, error.message) from None
    name = (title or "").strip() or productions.script_title(text, file.filename)
    source: TypeSource = "user"
    if type is None:
        type, source = productions.initial_type(text)
    if entity_id is None:
        entity_id = productions.default_entity_id(conn, org.id)
    try:
        production_id = productions.create_production(
            conn,
            org.id,
            title=name,
            type=type,
            budget_eur=budget_eur,
            entity_id=entity_id,
            cast=members,
            raw_text=text,
            type_source=source,
            analyzing=True,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    analysis_runs.claim(production_id)  # a new ID: never held
    try:
        _start(
            conn,
            background,
            request,
            org.id,
            production_id,
            llm=llm,
            strong=strong,
            refresh_approved=False,
            begun=True,
        )
    except BaseException:
        analysis_runs.release(production_id)
        raise
    return ProductionCreated(production_id=production_id)


@router.get("/productions", response_model=list[ProductionSummary])
def list_productions(org: CurrentOrg, conn: Db) -> list[ProductionSummary]:
    """The organization's scripts, newest first, each with its run state and slot totals.
    Pages poll it every 2 s while any row is `analyzing`; a row stuck past a run's longest
    time is failed here."""
    analysis_runs.fail_stalled(conn)
    return productions.list_productions(conn, org.id)


@router.get("/productions/{production_id}", response_model=ProductionAnalysis)
def get_production(
    production_id: int, org: CurrentOrg, conn: Db, request: Request
) -> ProductionAnalysis:
    """The production with its run state, saved scenes, slots, characters, cast suggestions
    and budget recovery. Before the first analysis `scenes` and `slots` are empty. 404 for
    another organization's production."""
    analysis_runs.fail_stalled(conn, production_id)
    analysis = slots.get_analysis(conn, org.id, production_id, str(request.base_url))
    if analysis is None:
        raise HTTPException(404, f"Unknown production: {production_id}")
    return analysis


@router.patch("/productions/{production_id}", response_model=ProductionAnalysis)
def update_production(
    production_id: int,
    update: ProductionUpdate,
    org: CurrentOrg,
    conn: Db,
    background: BackgroundTasks,
    request: Request,
    llm: FastLlm,
    strong: StrongLlm,
) -> ProductionAnalysis:
    """Applies the fields sent. A change of `type` or `cast` runs the analysis again (approved
    slots whose price or sponsors change go back to draft); 409 when either is sent while a
    run is going. 422 for a blank title, a budget not above 0, or an entity or cast creator
    outside the organization; nothing changes then. 404 for another organization's
    production."""
    _known(conn, org.id, production_id)
    reruns = bool({"type", "cast"} & update.model_fields_set)
    if reruns:
        _claim_idle(conn, org.id, production_id)
    started = False
    try:
        try:
            changed = productions.update_production(conn, org.id, production_id, update)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if reruns and changed:
            _start(
                conn,
                background,
                request,
                org.id,
                production_id,
                llm=llm,
                strong=strong,
                refresh_approved=True,
            )
            started = True
    finally:
        if reruns and not started:
            analysis_runs.release(production_id)
    analysis = slots.get_analysis(conn, org.id, production_id, str(request.base_url))
    assert analysis is not None
    return analysis


@router.post("/productions/{production_id}/analyze", status_code=202, response_model=ProductionRun)
def analyze_production(
    production_id: int,
    org: CurrentOrg,
    conn: Db,
    background: BackgroundTasks,
    request: Request,
    llm: FastLlm,
    strong: StrongLlm,
) -> ProductionRun:
    """Starts the analysis again (Retry, Run again); it runs after the response, poll
    `GET /api/productions`. 409 while a run is going, 404 for another organization's
    production."""
    _known(conn, org.id, production_id)
    _claim_idle(conn, org.id, production_id)
    try:
        _start(
            conn,
            background,
            request,
            org.id,
            production_id,
            llm=llm,
            strong=strong,
            # A Retry after a failed type or cast re-run still refreshes approved slots.
            refresh_approved=analysis_runs.refresh_pending(conn, production_id),
        )
    except BaseException:
        analysis_runs.release(production_id)
        raise
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None
    return production.run


@router.delete("/productions/{production_id}", status_code=204)
def delete_production(production_id: int, org: CurrentOrg, conn: Db) -> Response:
    """Removes the script and its slots. 409 while it analyzes, or when a slot is published,
    reserved or sold; 404 for another organization's production."""
    _known(conn, org.id, production_id)
    _claim_idle(conn, org.id, production_id)
    try:
        productions.delete_production(conn, org.id, production_id)
    except productions.ProductionHeld as error:
        raise HTTPException(409, str(error)) from None
    finally:
        analysis_runs.release(production_id)
    return Response(status_code=204)


@router.post("/productions/{production_id}/publish", response_model=PublishResult)
def publish_production(
    production_id: int,
    org: CurrentOrg,
    conn: Db,
    request: Request,
    background: BackgroundTasks,
    client: Annotated[ImageClient, Depends(image_gen)],
) -> PublishResult:
    """Publishes the approved slots to the Vault and returns their IDs. Draft, rejected and
    unsafe slots stay where they are; a second call returns no IDs. 404 for another
    organization's production, 409 while it is being analyzed. The pictures the Vault cards
    miss are then made in the background."""
    _known(conn, org.id, production_id)
    if analysis_runs.is_busy(conn, production_id):
        raise HTTPException(409, ALREADY_RUNNING)
    published = slots.publish_production(conn, org.id, production_id)
    if published is None:
        raise HTTPException(404, f"Unknown production: {production_id}")
    try:  # the slots are published: starting their pictures must not fail the request
        media_base = str(request.base_url)
        claimed = vault_images.claim(vault_overview.unmet_images(conn, org.id, media_base))
        if claimed:
            background.add_task(vault_images.run, org.id, claimed, media_base, client)
    except Exception:
        logger.exception("publish: the Vault pictures did not start (production %s)", production_id)
    return PublishResult(published_slot_ids=published)
