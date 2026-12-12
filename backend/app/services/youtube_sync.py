"""Re-pulls a connected creator's verified audience with the stored tokens: refreshes an
expired access token, and when Google reports the grant revoked (`invalid_grant`) marks the
connection failed and drops the stale verified audience instead of serving it silently."""

import logging
import sqlite3
from datetime import date, datetime
from typing import Literal

import httpx2

from app.services.cache import CacheMissError
from app.services.google_oauth import (
    GoogleOAuthError,
    InvalidGrantError,
    OAuthConfig,
    refresh_access_token,
)
from app.services.token_store import delete_tokens, load_tokens, update_tokens
from app.services.verified_audience import audience_from_reports, save_verified_audience
from app.services.youtube_analytics import AnalyticsClient, AnalyticsError, report_window

logger = logging.getLogger(__name__)

SyncResult = Literal["synced", "revoked", "failed", "not_connected", "no_data"]
REFRESH_MARGIN_S = 60


def mark_revoked(conn: sqlite3.Connection, creator_id: int, connection_id: int, ref: str) -> None:
    """The grant is gone: the connection is revoked with `last_error = 'access_revoked'`, its
    tokens deleted, and an OAuth-verified audience falls back to the estimate."""
    conn.execute(
        "UPDATE platform_connections SET revoked = 1, last_error = 'access_revoked' WHERE id = ?",
        (connection_id,),
    )
    conn.execute(
        "UPDATE creators SET verified_audience_json = NULL,"
        " audience_age_json = json_extract(estimated_audience_json, '$.age_band_shares'),"
        " diaspora_json = json_extract(estimated_audience_json, '$.country_shares'),"
        " audience_source = CASE WHEN estimated_audience_json IS NULL THEN NULL"
        " ELSE 'estimated' END"
        " WHERE id = ? AND json_extract(verified_audience_json, '$.verified_via') = 'oauth'",
        (creator_id,),
    )
    conn.commit()
    delete_tokens([ref])


def resync_creator(
    conn: sqlite3.Connection,
    creator_id: int,
    cfg: OAuthConfig,
    http: httpx2.Client,
    now: datetime,
) -> SyncResult:
    row = conn.execute(
        "SELECT c.id AS connection_id, c.token_ref, k.youtube_channel_id AS channel_id"
        " FROM platform_connections c JOIN creators k ON k.id = c.creator_id"
        " WHERE c.creator_id = ? AND c.platform = 'youtube' AND c.revoked = 0"
        " ORDER BY c.id DESC LIMIT 1",
        (creator_id,),
    ).fetchone()
    if row is None or not row["token_ref"]:
        return "not_connected"
    ref: str = row["token_ref"]
    tokens = load_tokens(ref)
    if tokens is None or not row["channel_id"]:
        return "failed"
    try:
        if tokens.expires_at - REFRESH_MARGIN_S <= now.timestamp():
            if tokens.refresh_token is None:
                raise InvalidGrantError("no refresh token")
            tokens = refresh_access_token(cfg, tokens.refresh_token, http, now.timestamp())
            update_tokens(ref, tokens)
        client = AnalyticsClient(tokens.access_token, http, refresh=True)
        start, end = report_window(date.fromtimestamp(now.timestamp()))
        audience = audience_from_reports(
            client.age_gender(row["channel_id"], start, end),
            client.countries(row["channel_id"], start, end),
            "oauth",
        )
    except InvalidGrantError:
        mark_revoked(conn, creator_id, row["connection_id"], ref)
        return "revoked"
    except (GoogleOAuthError, AnalyticsError, CacheMissError) as failure:
        logger.warning("YouTube sync failed for creator %s: %s", creator_id, failure)
        return "failed"
    if audience is None:
        return "no_data"
    save_verified_audience(conn, creator_id, audience)
    conn.execute(
        "UPDATE platform_connections SET last_sync = ?, last_error = NULL WHERE id = ?",
        (now.isoformat(), row["connection_id"]),
    )
    conn.commit()
    return "synced"
