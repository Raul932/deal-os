"""The outreach log (#160): when a rep copied a pitch or opened a brand's contact form. It is
kept per brand, not per opportunity, so it survives Radar rescans, which rebuild every
opportunity. Nothing is sent: the log only records that the rep took the pitch away."""

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime

from app.models.schemas import BrandOutreach, OutreachAction, OutreachCreate, Sponsor
from app.services.brand_contacts import brand_keys
from app.services.orgs import catalog_by_id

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


OutreachIndex = dict[str, BrandOutreach]


def _newer(a: BrandOutreach, b: BrandOutreach) -> bool:
    return (a.created_at, a.id) > (b.created_at, b.id)


def outreach_index(conn: sqlite3.Connection, org_id: int) -> tuple[OutreachIndex, list[Sponsor]]:
    """The org's outreach log read once: its newest row under every brand key it answers to
    (the logged name's own key and its catalog brand's key, as `best_contact` matches), plus
    the catalog used to build it. One query for the log and one for the catalog."""
    catalog = catalog_by_id(conn, org_id)
    rows = conn.execute(
        "SELECT * FROM brand_outreach WHERE org_id = ? ORDER BY created_at DESC, id DESC",
        (org_id,),
    ).fetchall()
    index: OutreachIndex = {}
    keys_of: dict[str, set[str]] = {}
    for row in rows:
        name: str = row["brand"]
        if name not in keys_of:
            keys_of[name] = brand_keys(catalog, name)
        outreach = _outreach(row)
        for key in keys_of[name]:
            if key and key not in index:
                index[key] = outreach
    return index, catalog


def outreach_in(
    index: OutreachIndex, catalog: Sequence[Sponsor], brand: str
) -> BrandOutreach | None:
    """The newest outreach to `brand` in a prebuilt index; no query."""
    found: BrandOutreach | None = None
    for key in brand_keys(catalog, brand):
        hit = index.get(key)
        if hit is not None and (found is None or _newer(hit, found)):
            found = hit
    return found


def latest_outreach(conn: sqlite3.Connection, org_id: int, brand: str) -> BrandOutreach | None:
    """The org's newest outreach to `brand`, matched like `best_contact` matches a contact:
    by `brand_key` ("Lidl" = "LIDL") or by catalog name variant."""
    index, catalog = outreach_index(conn, org_id)
    return outreach_in(index, catalog, brand)
