"""Inbound briefs: parse a pasted brief, then run the inbound graph on the edited one."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, llm_http_errors, strong_llm
from app.config import load_categories
from app.graphs import inbound
from app.models.schemas import BriefRunRequest, ParsedBrief, RunEvent
from app.services import pdf
from app.services.llm import ModelClient
from app.services.pdf import normalize_text

router = APIRouter(tags=["briefs"])


@router.post("/briefs/parse", response_model=ParsedBrief)
def parse_brief(
    org: CurrentOrg,
    conn: Db,
    llm: Annotated[ModelClient, Depends(fast_llm)],
    text: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> ParsedBrief:
    """Multipart: brief text, a PDF file, or both (then the text comes first). Errors: 400 with
    neither, 415 for a file that is not a PDF, 413 over 10 MB, 422 for a PDF without text."""
    data = file.file.read(pdf.MAX_PDF_BYTES + 1) if file is not None else b""
    if not data and not text:  # an empty file part (a blank form input) is no file
        raise HTTPException(400, "Send text or a file")
    if not data:
        brief_text = text or ""  # pasted text goes to the model as typed
    else:
        # PDF text is whitespace-normalised, and so is any pasted text sent with it
        brief_text = normalize_text(" ".join([*([text] if text else []), _pdf_text(data)]))
    with llm_http_errors():
        return inbound.parse_brief(conn, org.id, brief_text, client=llm)


def _pdf_text(data: bytes) -> str:
    if not pdf.is_pdf(data):
        raise HTTPException(415, "Upload a PDF")
    if len(data) > pdf.MAX_PDF_BYTES:
        raise HTTPException(413, "The PDF is over 10 MB")
    try:
        text = pdf.pdf_text(data)
    except pdf.PdfError:
        raise HTTPException(415, "Upload a PDF") from None
    if not text.strip():
        raise HTTPException(422, "The PDF has no text layer (is it scanned?)")
    return text


def _shared_category(category: str | None) -> str | None:
    """The shared category name for `category` (case and spacing ignored), None for none."""
    if category is None or not category.strip():
        return None
    key = category.strip().casefold().replace(" ", "_").replace("-", "_")
    for name in load_categories():
        if name.casefold() == key:
            return name
    raise HTTPException(422, f"Unknown category: {category}")


def shared_category_brief(body: BriefRunRequest) -> BriefRunRequest:
    """The run request with its brief's category matched to the shared categories, ignoring
    case; an unknown one is 422 (checked here so it answers before the stream starts)."""
    body.brief.category = _shared_category(body.brief.category)
    return body


@router.post("/briefs/run", response_class=EventSourceResponse)
async def run_brief(
    body: Annotated[BriefRunRequest, Depends(shared_category_brief)],
    org: CurrentOrg,
    request: Request,
    llm: Annotated[ModelClient, Depends(fast_llm)],
    strong: Annotated[ModelClient, Depends(strong_llm)],
) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the offer ID in `result_id`."""
    # Each graph step sends `running` then `done`; an `error` event ends the stream.
    events = inbound.run_inbound(
        org.id, body, creators_api.today(), str(request.base_url), llm, strong=strong
    )
    async for event in events:
        yield event
