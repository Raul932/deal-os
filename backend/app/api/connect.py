"""YouTube OAuth: Google consent, then the creator's official age, gender and country shares
as the verified audience. Not header-scoped: a browser navigation cannot send `X-Org-Id`, and
the `start` link names the organization, and the random single-use `state` (stored server-side,
bound to that organization and creator and to the browser through a cookie nonce) decides what
the callback may attach. Tokens never reach a response, a log, the database or the cache."""

import logging
import sqlite3
import time
from datetime import UTC, date, datetime
from typing import Annotated, Literal

import httpx2
from fastapi import APIRouter, Cookie, Depends, HTTPException
from fastapi.responses import RedirectResponse

from app.api.deps import Db, GoogleDeps, google_deps
from app.config import FRONTEND_URL
from app.services.cache import CacheMissError, demo_mode
from app.services.connections import replace_youtube_connection
from app.services.google_oauth import (
    GoogleOAuthError,
    authorize_url,
    exchange_code,
    has_scopes,
    revoke_token,
)
from app.services.oauth_state import STATE_TTL_S, consume_state, create_state
from app.services.token_store import delete_tokens, load_tokens, save_tokens
from app.services.verified_audience import audience_from_reports, save_verified_audience
from app.services.youtube_analytics import AnalyticsClient, AnalyticsError, report_window

logger = logging.getLogger(__name__)

router = APIRouter(tags=["connect"])

Google = Annotated[GoogleDeps, Depends(google_deps)]
ConnectError = Literal["denied", "wrong_channel", "no_data", "failed"]

NOT_CONFIGURED = "YouTube OAuth is not configured: set GOOGLE_OAUTH_CLIENT_ID and _SECRET"
NONCE_COOKIE = "yt_oauth_nonce"


def _channel_of(conn: sqlite3.Connection, creator_id: int, org_id: int) -> tuple[bool, str | None]:
    """Whether the creator exists in that organization, and its YouTube channel ID."""
    row = conn.execute(
        "SELECT youtube_channel_id FROM creators WHERE id = ? AND org_id = ?",
        (creator_id, org_id),
    ).fetchone()
    return (row is not None, row["youtube_channel_id"] if row else None)


def _profile(creator_id: int, query: str) -> RedirectResponse:
    return RedirectResponse(f"{FRONTEND_URL}/creators/{creator_id}?{query}", status_code=307)


def _fail(creator_id: int, reason: ConnectError) -> RedirectResponse:
    return _profile(creator_id, f"connect_error={reason}")


def _warn(creator_id: int, error: Exception | str) -> None:
    logger.warning("YouTube connect failed for creator %s: %s", creator_id, error)


@router.get("/connect/youtube/start", response_class=RedirectResponse, status_code=307)
def start_youtube_connect(
    creator_id: int, org_id: int, conn: Db, google: Google
) -> RedirectResponse:
    """307 to Google's consent screen. A creator that is not in the organization → 404, no
    OAuth client → 503. Sets the HttpOnly cookie that ties the callback to this browser."""
    exists, _ = _channel_of(conn, creator_id, org_id)
    if not exists:
        raise HTTPException(404, f"Unknown creator: {creator_id}")
    cfg = google.config
    if cfg is None:
        raise HTTPException(503, NOT_CONFIGURED)
    state, nonce = create_state(conn, org_id, creator_id, time.time())
    response = RedirectResponse(authorize_url(cfg, state), status_code=307)
    response.set_cookie(
        NONCE_COOKIE,
        nonce,
        max_age=STATE_TTL_S,
        path="/api/connect/youtube",
        httponly=True,
        samesite="lax",
    )
    return response


def _revoke_old_grants(old_refs: list[str], http: httpx2.Client) -> None:
    """Best effort: asks Google to revoke the replaced refresh tokens, then deletes them."""
    try:
        for ref in old_refs:
            old = load_tokens(ref)
            if old is not None and old.refresh_token:
                revoke_token(old.refresh_token, http)
    except (OSError, ValueError) as failure:
        logger.warning("Could not read old YouTube tokens: %s", type(failure).__name__)
    try:
        delete_tokens(old_refs)
    except (OSError, ValueError) as failure:
        logger.warning("Could not delete old YouTube tokens: %s", type(failure).__name__)


@router.get("/connect/youtube/callback", response_class=RedirectResponse, status_code=307)
def finish_youtube_connect(
    state: str,
    conn: Db,
    google: Google,
    code: str | None = None,
    error: str | None = None,
    yt_oauth_nonce: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    """Google's redirect. A state that is unknown, used, expired, from another browser or
    for another organization → 400; otherwise back to the profile with `?connected=youtube`
    or `?connect_error=denied|wrong_channel|no_data|failed`."""
    cfg = google.config
    if cfg is None:
        raise HTTPException(503, NOT_CONFIGURED)
    issued = consume_state(conn, state, yt_oauth_nonce, time.time())
    if issued is None:
        raise HTTPException(400, "Invalid or expired OAuth state")
    org_id, creator_id = issued
    exists, known_channel = _channel_of(conn, creator_id, org_id)
    if not exists:
        raise HTTPException(400, "Invalid or expired OAuth state")
    if error is not None or not code:
        return _fail(creator_id, "denied")

    try:
        tokens = exchange_code(cfg, code, google.http, time.time())
    except GoogleOAuthError as failure:
        _warn(creator_id, failure)
        return _fail(creator_id, "failed")
    if not has_scopes(tokens.scope):
        return _fail(creator_id, "denied")

    client = AnalyticsClient(tokens.access_token, google.http, refresh=not demo_mode())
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
    except (OSError, ValueError) as failure:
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
        try:
            delete_tokens([ref])
        except (OSError, ValueError):
            logger.warning("Could not delete the unused YouTube tokens")
        _warn(creator_id, failure)
        return _fail(creator_id, "failed")
    _revoke_old_grants(old_refs, google.http)
    if audience is None:
        return _fail(creator_id, "no_data")
    return _profile(creator_id, "connected=youtube")
