"""The client link of an offer (#128). The token is the key: no `X-Org-Id`, so this router is
included outside the organization scope."""

from fastapi import APIRouter, HTTPException

from app.api.deps import Db
from app.models.schemas import SharedOffer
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
