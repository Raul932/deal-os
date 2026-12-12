"""Inbound briefs. Parsing is real; the run is a stub until #11."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.sse import EventSourceResponse

from app.api.deps import CurrentOrg, Db, fast_llm
from app.api.mocks import mock_events
from app.graphs import inbound
from app.models.schemas import BriefRunRequest, ParsedBrief, RunEvent
from app.services.cache import CacheMissError
from app.services.llm import LlmConfigError, LlmError, ModelClient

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
    try:
        return inbound.parse_brief(conn, org.id, text, client=llm)
    except CacheMissError:
        raise HTTPException(
            503, "This brief is not cached in demo mode: re-warm the cache or turn DEMO_MODE off"
        ) from None
    except LlmConfigError as error:
        raise HTTPException(503, str(error)) from None
    except LlmError as error:
        raise HTTPException(502, str(error)) from None


@router.post("/briefs/run", response_class=EventSourceResponse)
async def run_brief(body: BriefRunRequest) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the offer ID in `result_id`."""
    async for event in mock_events("events_brief_run", RunEvent):
        yield event
