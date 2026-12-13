"""The client link of an offer (#128). The token is the key: no `X-Org-Id`, so this router is
included outside the organization scope. The client answers on it (#131)."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from app.api.deps import Db
from app.models.schemas import ClientAnswerRequest, SharedOffer
from app.services import offers

router = APIRouter(tags=["share"])


@router.get("/share/{token}", response_model=SharedOffer)
def get_shared_offer(token: str, conn: Db) -> SharedOffer:
    """The offer's client view: only the creators included after the saved edits, at their
    saved prices, with no blocked creator, findings or scores."""
    shared = offers.get_shared_offer(conn, token)
    if shared is None:
        raise HTTPException(404, "Unknown share link")
    return shared


@router.post("/share/{token}/answer", response_model=SharedOffer)
def answer_shared_offer(token: str, body: ClientAnswerRequest, conn: Db) -> SharedOffer:
    """The client accepts the offer or asks for changes. An accept sets the deal Won. 404 for an
    unknown link, 409 when the link is closed (already answered, Won, Lost, archived or with no
    creator), 422 for a Tier 2 accept on an offer without Tier 2 extras."""
    try:
        shared = offers.answer_offer(conn, token, body, datetime.now(UTC))
    except (offers.AnswerError, offers.AnswerChangedError) as error:
        raise HTTPException(409, str(error)) from error
    except offers.AnswerTierError as error:
        raise HTTPException(422, str(error)) from error
    if shared is None:
        raise HTTPException(404, "Unknown share link")
    return shared
