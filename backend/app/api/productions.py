"""Productions: script upload, analysis and publishing to the Vault. Stub until the
production graph lands."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.sse import EventSourceResponse

from app.api.mocks import mock, mock_events
from app.models.schemas import (
    ProductionAnalysis,
    ProductionCreated,
    ProductionType,
    PublishResult,
    RunEvent,
)

router = APIRouter(tags=["productions"])


@router.post("/productions", status_code=201, response_model=ProductionCreated)
def create_production(
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()],
    type: Annotated[ProductionType, Form()],
    budget_eur: Annotated[float, Form()],
    entity_id: Annotated[int | None, Form()] = None,
    cast: Annotated[str, Form(description="JSON list of CastMemberInput")] = "[]",
) -> ProductionCreated:
    return mock("production_created", ProductionCreated)


@router.get("/productions/{production_id}", response_model=ProductionAnalysis)
def get_production(production_id: int) -> ProductionAnalysis:
    return mock("production_analysis", ProductionAnalysis)


@router.post("/productions/{production_id}/publish", response_model=PublishResult)
def publish_production(production_id: int) -> PublishResult:
    return mock("publish_result", PublishResult)


@router.post("/productions/{production_id}/analyze", response_class=EventSourceResponse)
async def analyze_production(production_id: int) -> AsyncIterator[RunEvent]:
    """SSE: one `RunEvent` per step; the last one carries the production ID in `result_id`."""
    async for event in mock_events("events_production_analyze", RunEvent):
        yield event
