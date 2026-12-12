"""Offers saved by a run, always read inside one organization. The tiers, `excluded` and the
parsed brief are stored as JSON; the row keeps `total_eur` (Tier 1's total) for listings."""

import json
import secrets
import sqlite3

from pydantic import TypeAdapter

from app.models.schemas import Offer, OfferCreator, OfferTier, ParsedBrief

_CREATORS = TypeAdapter(list[OfferCreator])


def save_offer(conn: sqlite3.Connection, org_id: int, offer: Offer) -> Offer:
    """Inserts the offer and commits. `offer.id` and `offer.share_token` are ignored: the
    returned offer carries the new id and a fresh token."""
    token = secrets.token_urlsafe(16)
    if offer.source == "radar" and offer.source_campaign_id is not None:
        if not conn.in_transaction:
            # The write lock keeps a scan from deleting the campaign between check and insert.
            conn.execute("BEGIN IMMEDIATE")
        still_there = conn.execute(
            "SELECT 1 FROM opportunities o JOIN campaigns c ON c.id = o.campaign_id"
            " WHERE c.id = ? AND c.org_id = ? AND c.is_current = 1 AND o.brand = ? LIMIT 1",
            (offer.source_campaign_id, org_id, offer.brand),
        ).fetchone()
        if still_there is None:
            conn.rollback()
            raise LookupError(
                "The rival campaign changed while the offer was being built (a radar scan"
                " replaced it); run the build again"
            )
    cur = conn.execute(
        "INSERT INTO offers (org_id, source, brand, category, competitors_json, cooldown_days,"
        " excluded_json, source_campaign_id, parsed_brief_json, tier1_json, tier2_json,"
        " total_eur, share_token, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            offer.source,
            offer.brand,
            offer.category,
            json.dumps(offer.competitors),
            offer.cooldown_days,
            _CREATORS.dump_json(offer.excluded).decode(),
            offer.source_campaign_id,
            offer.parsed_brief.model_dump_json(),
            offer.tier1.model_dump_json(),
            offer.tier2.model_dump_json(),
            offer.tier1.total_eur,
            token,
            offer.created_at.isoformat(),
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return offer.model_copy(update={"id": cur.lastrowid, "share_token": token})


def find_radar_offer(
    conn: sqlite3.Connection, org_id: int, campaign_id: int, brand: str
) -> int | None:
    """The id of the newest radar offer built for this rival campaign and counter brand."""
    row = conn.execute(
        "SELECT id FROM offers WHERE org_id = ? AND source = 'radar' AND source_campaign_id = ?"
        " AND brand = ? ORDER BY id DESC LIMIT 1",
        (org_id, campaign_id, brand),
    ).fetchone()
    return row["id"] if row else None


def get_offer(conn: sqlite3.Connection, org_id: int, offer_id: int) -> Offer | None:
    """The offer if it belongs to the organization, else None."""
    row = conn.execute(
        "SELECT * FROM offers WHERE id = ? AND org_id = ?", (offer_id, org_id)
    ).fetchone()
    if row is None:
        return None
    return Offer(
        id=row["id"],
        source=row["source"],
        brand=row["brand"],
        category=row["category"],
        created_at=row["created_at"],
        parsed_brief=ParsedBrief.model_validate_json(row["parsed_brief_json"]),
        competitors=json.loads(row["competitors_json"]),
        cooldown_days=row["cooldown_days"],
        tier1=OfferTier.model_validate_json(row["tier1_json"]),
        tier2=OfferTier.model_validate_json(row["tier2_json"]),
        excluded=_CREATORS.validate_json(row["excluded_json"]),
        share_token=row["share_token"],
        source_campaign_id=row["source_campaign_id"],
    )
