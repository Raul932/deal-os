"""Inbound briefs: parse a pasted brief, then run the inbound graph on the edited one."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm, llm_http_errors
from app.graphs import inbound
from app.models.schemas import BriefRunRequest, ParsedBrief, RunEvent
from app.services.llm import ModelClient

router = APIRouter(tags=["briefs"])


@router.post("/briefs/parse", response_model=ParsedBrief)
def parse_brief(
    org: CurrentOrg,
    conn: Db,
    llm: Annotated[ModelClient, Depends(fast_llm)],
    text: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> ParsedBrief:
    """Multipart: brief text, a file (PDF from #18), or both. Text is required for now."""
    if not text and file is None:
        raise HTTPException(400, "Send text or a file")
    if not text:
        raise HTTPException(400, "Paste the brief text: PDF upload comes in #18")
    with llm_http_errors():
        return inbound.parse_brief(conn, org.id, text, client=llm)


@router.post("/briefs/run", response_class=EventSourceResponse)
async def run_brief(
    body: BriefRunRequest,
    org: CurrentOrg,
    request: Request,
    llm: Annotated[ModelClient, Depends(fast_llm)],
) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the offer ID in `result_id`."""
    # Each graph step sends `running` then `done`; an `error` event ends the stream.
    events = inbound.run_inbound(org.id, body, creators_api.today(), str(request.base_url), llm)
    async for event in events:
        yield event
