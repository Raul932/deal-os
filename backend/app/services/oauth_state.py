"""The OAuth `state`: a random, single-use value stored server-side with a short expiry and
bound to the organization and creator that started the flow, and to the browser through an
HttpOnly cookie nonce (only its hash is stored)."""

import hashlib
import hmac
import secrets
import sqlite3

STATE_TTL_S = 600


def _hash(nonce: str) -> str:
    return hashlib.sha256(nonce.encode()).hexdigest()


def create_state(
    conn: sqlite3.Connection, org_id: int, creator_id: int, now: float
) -> tuple[str, str]:
    """(state, browser nonce). Expired rows are dropped on the way."""
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,))
    conn.execute(
        "INSERT INTO oauth_states (state, org_id, creator_id, nonce_hash, expires_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (state, org_id, creator_id, _hash(nonce), now + STATE_TTL_S),
    )
    conn.commit()
    return state, nonce


def consume_state(
    conn: sqlite3.Connection, state: str, nonce: str | None, now: float
) -> tuple[int, int] | None:
    """(org_id, creator_id) the state was issued for, or None if it is unknown, used,
    expired or the browser nonce does not match. A known state is always used up."""
    row = conn.execute(
        "SELECT org_id, creator_id, nonce_hash, expires_at FROM oauth_states WHERE state = ?",
        (state,),
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    conn.commit()
    if now > row["expires_at"] or not nonce:
        return None
    if not hmac.compare_digest(row["nonce_hash"], _hash(nonce)):
        return None
    return row["org_id"], row["creator_id"]
