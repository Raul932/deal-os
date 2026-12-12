"""A creator's platform connections. The row keeps an opaque `token_ref`, never a token."""

import sqlite3
from datetime import datetime


def replace_youtube_connection(
    conn: sqlite3.Connection,
    creator_id: int,
    *,
    connected_by: str,
    token_ref: str,
    scopes: str,
    now: datetime,
) -> list[str]:
    """Revokes the creator's live `youtube` rows and inserts the new one. Returns the old
    rows' token refs, to delete from the secrets file once the caller has committed."""
    old = [
        row["token_ref"]
        for row in conn.execute(
            "SELECT token_ref FROM platform_connections"
            " WHERE creator_id = ? AND platform = 'youtube' AND revoked = 0",
            (creator_id,),
        )
        if row["token_ref"]
    ]
    conn.execute(
        "UPDATE platform_connections SET revoked = 1"
        " WHERE creator_id = ? AND platform = 'youtube' AND revoked = 0",
        (creator_id,),
    )
    stamp = now.isoformat()
    conn.execute(
        "INSERT INTO platform_connections"
        " (creator_id, platform, connected_by, token_ref, scopes, connected_at, last_sync)"
        " VALUES (?, 'youtube', ?, ?, ?, ?, ?)",
        (creator_id, connected_by, token_ref, scopes, stamp, stamp),
    )
    return old
