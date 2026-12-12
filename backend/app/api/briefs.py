"""Inbound briefs: parse a pasted brief, then run the inbound graph on the edited one."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, fast_llm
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
async def run_brief(
    body: BriefRunRequest, org: CurrentOrg, request: Request
) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the offer ID in `result_id`."""
    # Each graph step sends `running` then `done`; an `error` event ends the stream.
    events = inbound.run_inbound(org.id, body, creators_api.today(), str(request.base_url))
    async for event in events:
        yield event
