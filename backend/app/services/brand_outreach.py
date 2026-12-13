"""The outreach log (#160): when a rep copied a pitch or opened a brand's contact form. It is
kept per brand, not per opportunity, so it survives Radar rescans, which rebuild every
opportunity. Nothing is sent: the log only records that the rep took the pitch away."""

import sqlite3
from datetime import UTC, datetime

from app.models.schemas import BrandOutreach, OutreachAction, OutreachCreate
from app.services.orgs import brand_key

_CHANNEL: dict[OutreachAction, str] = {
    "copy_email": "email",
    "copy_form": "form",
    "open_form": "form",
}
# The tables an id in `OutreachCreate` may point at; each one must be the org's.
_REFERENCES = (
    ("contact_id", "brand_contacts"),
    ("offer_id", "offers"),
    ("campaign_id", "campaigns"),
)


def _outreach(row: sqlite3.Row) -> BrandOutreach:
    return BrandOutreach(
        id=row["id"],
        brand=row["brand"],
        channel=row["channel"],
        action=row["action"],
        created_at=row["created_at"],
    )


def _owned(conn: sqlite3.Connection, org_id: int, table: str, row_id: int) -> bool:
    return (
        conn.execute(
            f"SELECT 1 FROM {table} WHERE id = ? AND org_id = ?", (row_id, org_id)
        ).fetchone()
        is not None
    )


def log_outreach(
    conn: sqlite3.Connection, org_id: int, body: OutreachCreate, now: datetime
) -> BrandOutreach | None:
    """Stores one outreach row; `None` when a referenced contact, offer or campaign is not
    the org's."""
    for field, table in _REFERENCES:
        row_id: int | None = getattr(body, field)
        if row_id is not None and not _owned(conn, org_id, table, row_id):
            return None
    cursor = conn.execute(
        "INSERT INTO brand_outreach (org_id, brand, channel, contact_id, offer_id, campaign_id,"
        " action, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            body.brand,
            _CHANNEL[body.action],
            body.contact_id,
            body.offer_id,
            body.campaign_id,
            body.action,
            now.astimezone(UTC).isoformat(),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM brand_outreach WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _outreach(row)


def latest_outreach(conn: sqlite3.Connection, org_id: int, brand: str) -> BrandOutreach | None:
    """The org's newest outreach to `brand`, matched by `brand_key` ("Lidl" = "LIDL")."""
    wanted = brand_key(brand)
    if not wanted:
        return None
    rows = conn.execute(
        "SELECT * FROM brand_outreach WHERE org_id = ? ORDER BY created_at DESC, id DESC",
        (org_id,),
    ).fetchall()
    for row in rows:
        if brand_key(row["brand"]) == wanted:
            return _outreach(row)
    return None
