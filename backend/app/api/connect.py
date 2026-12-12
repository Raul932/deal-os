"""YouTube OAuth: Google consent, then the creator's official age, gender and country shares
as the verified audience. Not header-scoped: a browser navigation cannot send `X-Org-Id`, and
the creator implies the organization; the signed `state` carries the creator ID. Tokens never
reach a response, a log, the database or the cache."""

import logging
import sqlite3
import time
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse

from app.api.deps import Db, GoogleDeps, google_deps
from app.config import FRONTEND_URL
from app.services.cache import CacheMissError
from app.services.connections import replace_youtube_connection
from app.services.google_oauth import (
    GoogleOAuthError,
    authorize_url,
    exchange_code,
    has_scopes,
    sign_state,
    verify_state,
)
from app.services.token_store import delete_tokens, save_tokens
from app.services.verified_audience import audience_from_reports, save_verified_audience
from app.services.youtube_analytics import AnalyticsClient, AnalyticsError, report_window

logger = logging.getLogger(__name__)

router = APIRouter(tags=["connect"])

Google = Annotated[GoogleDeps, Depends(google_deps)]
ConnectError = Literal["denied", "wrong_channel", "no_data", "failed"]

NOT_CONFIGURED = "YouTube OAuth is not configured: set GOOGLE_OAUTH_CLIENT_ID and _SECRET"


def _channel_of(conn: sqlite3.Connection, creator_id: int) -> tuple[bool, str | None]:
    """Whether the creator exists, and its YouTube channel ID."""
    row = conn.execute(
        "SELECT youtube_channel_id FROM creators WHERE id = ?", (creator_id,)
    ).fetchone()
    return (row is not None, row["youtube_channel_id"] if row else None)


def _profile(creator_id: int, query: str) -> RedirectResponse:
    return RedirectResponse(f"{FRONTEND_URL}/creators/{creator_id}?{query}", status_code=307)


def _fail(creator_id: int, reason: ConnectError) -> RedirectResponse:
    return _profile(creator_id, f"connect_error={reason}")


def _warn(creator_id: int, error: Exception | str) -> None:
    logger.warning("YouTube connect failed for creator %s: %s", creator_id, error)


@router.get("/connect/youtube/start", response_class=RedirectResponse, status_code=307)
def start_youtube_connect(creator_id: int, conn: Db, google: Google) -> RedirectResponse:
    """307 to Google's consent screen. Unknown creator → 404, no OAuth client → 503."""
    exists, _ = _channel_of(conn, creator_id)
    if not exists:
        raise HTTPException(404, f"Unknown creator: {creator_id}")
    cfg = google.config
    if cfg is None:
        raise HTTPException(503, NOT_CONFIGURED)
    state = sign_state(creator_id, cfg.client_secret, time.time())
    return RedirectResponse(authorize_url(cfg, state), status_code=307)


@router.get("/connect/youtube/callback", response_class=RedirectResponse, status_code=307)
def finish_youtube_connect(
    state: str,
    conn: Db,
    google: Google,
    code: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google's redirect. A bad or expired `state` → 400; otherwise back to the profile with
    `?connected=youtube` or `?connect_error=denied|wrong_channel|no_data|failed`."""
    cfg = google.config
    if cfg is None:
        raise HTTPException(503, NOT_CONFIGURED)
    creator_id = verify_state(state, cfg.client_secret, time.time())
    if creator_id is None:
        raise HTTPException(400, "Invalid or expired OAuth state")
    exists, known_channel = _channel_of(conn, creator_id)
    if not exists:
        raise HTTPException(404, f"Unknown creator: {creator_id}")
    if error is not None or not code:
        return _fail(creator_id, "denied")

    try:
        tokens = exchange_code(cfg, code, google.http, time.time())
    except GoogleOAuthError as failure:
        _warn(creator_id, failure)
        return _fail(creator_id, "failed")
    if not has_scopes(tokens.scope):
        return _fail(creator_id, "denied")

    client = AnalyticsClient(tokens.access_token, google.http)
    try:
        channel = client.my_channel()
        if channel is None or (known_channel and channel[0] != known_channel):
            return _fail(creator_id, "wrong_channel")
        channel_id, title = channel
        start, end = report_window(date.today())
        audience = audience_from_reports(
            client.age_gender(channel_id, start, end),
            client.countries(channel_id, start, end),
            "oauth",
        )
    except (AnalyticsError, CacheMissError) as failure:
        _warn(creator_id, failure)
        return _fail(creator_id, "failed")

    try:
        ref = save_tokens(tokens, channel_id)
    except OSError as failure:
        _warn(creator_id, type(failure).__name__)
        return _fail(creator_id, "failed")
    try:
        old_refs = replace_youtube_connection(
            conn,
            creator_id,
            connected_by=title,
            token_ref=ref,
            scopes=tokens.scope,
            now=datetime.now(UTC),
        )
        if not known_channel:
            conn.execute(
                "UPDATE creators SET youtube_channel_id = ? WHERE id = ?", (channel_id, creator_id)
            )
        if audience is not None:
            save_verified_audience(conn, creator_id, audience)
        conn.commit()
    except sqlite3.Error as failure:
        conn.rollback()
        delete_tokens([ref])
        _warn(creator_id, failure)
        return _fail(creator_id, "failed")
    delete_tokens(old_refs)
    if audience is None:
        return _fail(creator_id, "no_data")
    return _profile(creator_id, "connected=youtube")
