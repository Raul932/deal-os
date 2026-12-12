"""Inbound briefs. Stub until the inbound graph lands."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.sse import EventSourceResponse

from app.api.mocks import mock, mock_events
from app.models.schemas import BriefRunRequest, ParsedBrief, RunEvent

router = APIRouter(tags=["briefs"])


@router.post("/briefs/parse", response_model=ParsedBrief)
def parse_brief(
    text: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> ParsedBrief:
    """Multipart: brief text, a file (PDF from Phase 2c), or both."""
    if not text and file is None:
        raise HTTPException(400, "Send text or a file")
    return mock("parsed_brief", ParsedBrief)


@router.post("/briefs/run", response_class=EventSourceResponse)
async def run_brief(body: BriefRunRequest) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the offer ID in `result_id`."""
    async for event in mock_events("events_brief_run", RunEvent):
        yield event
