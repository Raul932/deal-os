"""Inbound briefs. Stub until the inbound graph lands."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.api.mocks import mock
from app.models.schemas import ParsedBrief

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
