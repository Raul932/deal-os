"""Live analysis of one post URL. Stub until the detection layers land."""

from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.sse import EventSourceResponse

from app.api.mocks import mock_events
from app.models.schemas import AnalyzeUrlEvent, AnalyzeUrlRequest

router = APIRouter(tags=["analyze_url"])


@router.post("/analyze-url", response_class=EventSourceResponse)
async def analyze_url(body: AnalyzeUrlRequest) -> AsyncIterator[AnalyzeUrlEvent]:
    """SSE: there is no GET for the result, so the last event carries it in `result`."""
    async for event in mock_events("events_analyze_url", AnalyzeUrlEvent):
        yield event
