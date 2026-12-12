"""YouTube OAuth. Not header-scoped: a browser navigation cannot send `X-Org-Id`, and the
creator implies the organization. Stub: skips Google and lands back on the profile."""

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from app.config import FRONTEND_URL

router = APIRouter(tags=["connect"])


@router.get("/connect/youtube/start", response_class=RedirectResponse, status_code=307)
def start_youtube_connect(creator_id: int) -> RedirectResponse:
    return RedirectResponse(
        f"/api/connect/youtube/callback?code=mock&state={creator_id}", status_code=307
    )


@router.get("/connect/youtube/callback", response_class=RedirectResponse, status_code=307)
def finish_youtube_connect(code: str, state: str) -> RedirectResponse:
    return RedirectResponse(f"{FRONTEND_URL}/creators/{state}?connected=youtube", status_code=307)
