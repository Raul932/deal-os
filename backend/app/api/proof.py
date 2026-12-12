"""Proof of delivery for a published post. Stub until the proof check lands."""

from fastapi import APIRouter

from app.api.mocks import mock
from app.models.schemas import ProofReport, ProofRequest

router = APIRouter(tags=["proof"])


@router.post("/proof", response_model=ProofReport)
def create_proof(body: ProofRequest) -> ProofReport:
    return mock("proof_report", ProofReport)
