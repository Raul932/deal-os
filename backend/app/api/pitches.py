"""Pitch emails. Stub until the pitch generator lands."""

from fastapi import APIRouter

from app.api.mocks import mock
from app.models.schemas import PitchEmail, PitchRequest

router = APIRouter(tags=["pitches"])


@router.post("/pitches", response_model=PitchEmail)
def create_pitch(body: PitchRequest) -> PitchEmail:
    return mock("pitch_email", PitchEmail)
