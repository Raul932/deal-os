"""Post-campaign proof (#131 Part C, #41): one included creator's published post for a Won
deal, checked against the deal and stored with it."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import DEMO_MISS, CurrentOrg, Db, proof_deps
from app.models.schemas import ProofReport, ProofRequest
from app.services import proof
from app.services.post_url import UnsupportedUrlError

router = APIRouter(tags=["proof"])


@router.post("/proof", response_model=ProofReport)
def create_proof(
    body: ProofRequest,
    org: CurrentOrg,
    conn: Db,
    deps: Annotated[proof.ProofDeps, Depends(proof_deps)],
) -> ProofReport:
    """Fetches the post fresh (up to a minute) and returns the stored report; a second check of
    the same creator replaces it. 404: unknown offer or a creator not included; 409: the deal is
    not Won; 422: not one YouTube or TikTok video (Instagram included), or no such post; 502:
    the platform did not answer; 503: its key or token is not set, or DEMO_MODE
    is on and the post is not cached."""
    try:
        return proof.run_proof(conn, org.id, body, deps, datetime.now(UTC))
    except proof.ProofNotFound as error:
        raise HTTPException(404, str(error)) from error
    except proof.ProofNotWon as error:
        raise HTTPException(409, str(error)) from error
    except (UnsupportedUrlError, proof.ProofPostMissing) as error:
        raise HTTPException(422, str(error)) from error
    except proof.ProofDemoMiss:
        raise HTTPException(503, DEMO_MISS) from None
    except proof.ProofUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except proof.ProofFetchError as error:
        raise HTTPException(502, str(error)) from error
