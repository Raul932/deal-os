"""Creators and their ledger as the API serves them, always inside one organization.
`orgs.py` uses `creator_summary`, so this module must not import `orgs.py`."""

import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import cast, get_args

from pydantic import ValidationError

from app.config import PricingConfig, load_categories, load_pricing
from app.models.schemas import (
    AgeBand,
    Audience,
    AudienceSource,
    Cooldown,
    CreatorMetrics,
    CreatorProfile,
    CreatorSummary,
    CreatorUpdate,
    Exposure,
    Handles,
    PriceTier,
    WatchReason,
)
from app.services.platforms import creator_platforms
from app.services.pricing import creator_tier

AGE_BANDS: tuple[AgeBand, ...] = get_args(AgeBand)  # youngest first


@dataclass(frozen=True)
class CreatorTerms:
    """A creator's pricing rules. `base_fee_eur` is None for a creator with no fee set yet (priced
    from `starting_fee`);
    the refused categories and own multipliers count for every creator."""

    base_fee_eur: float | None
    refused_categories: tuple[str, ...]
    category_factors: Mapping[str, float]


NO_TERMS = CreatorTerms(None, (), {})
"""A creator priced by views × CPM with no refusals and no own multipliers."""


class NameTakenError(ValueError):
    """Another creator of the organization already has this name (letter case ignored)."""


def _refused(row: sqlite3.Row) -> list[str]:
    return [str(c) for c in json.loads(row["refused_categories_json"] or "[]")]


def _factors(row: sqlite3.Row) -> dict[str, float]:
    raw: object = json.loads(row["category_factors_json"] or "{}")
    if not isinstance(raw, dict):
        return {}
    return {str(k): float(v) for k, v in raw.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def creator_terms(row: sqlite3.Row) -> CreatorTerms:
    """The creator's pricing rules. The base fee counts only when the creator is premium with
    a fee above 0 (a premium flag without a fee prices by CPM, never at €0)."""
    fee = row["base_fee_eur"]
    base = float(fee) if row["is_premium"] and fee is not None and fee > 0 else None
    return CreatorTerms(base, tuple(_refused(row)), _factors(row))


DEFAULT_COOLDOWN_DAYS = 60
RECENT_POSTS = 10


def local_day(value: str, tz: tzinfo | None = None) -> date:
    """The calendar day of `posted_at` in local time, the zone `today()` uses. `tz` is for
    tests. A value without a zone is taken as already local."""
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        return moment.date()
    return moment.astimezone(tz).date()


def active_cooldowns(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int | None,
    today: date,
    *,
    roster_only: bool = False,
) -> list[Cooldown]:
    """Per creator and brand, from its latest `paid_ad`: the brand's catalog cooldown (60 days
    if the brand is not in the catalog) from the post date. Active while `days_left >= 0`.
    `roster_only` leaves out creators who are not on the roster."""
    sql = (
        "SELECT b.id, b.creator_id, c.name AS creator_name, b.brand, b.category, b.posted_at,"
        " s.cooldown_days"
        " FROM brand_exposures b JOIN creators c ON c.id = b.creator_id"
        " LEFT JOIN sponsor_catalog s ON s.org_id = c.org_id AND s.brand = b.brand"
        " WHERE c.org_id = ? AND b.exposure_type = 'paid_ad' AND b.in_catalog = 1"
    )
    params: list[int] = [org_id]
    if creator_id is not None:
        sql += " AND b.creator_id = ?"
        params.append(creator_id)
    if roster_only:
        sql += " AND c.is_roster = 1"
    rows = conn.execute(sql + " ORDER BY b.posted_at DESC, b.id DESC", params).fetchall()
    seen: set[tuple[int, str]] = set()
    cooldowns: list[Cooldown] = []
    for row in rows:
        key = (row["creator_id"], row["brand"])
        if key in seen:
            continue
        seen.add(key)
        started = local_day(row["posted_at"])
        days = row["cooldown_days"] if row["cooldown_days"] is not None else DEFAULT_COOLDOWN_DAYS
        ends = started + timedelta(days=days)
        days_left = (ends - today).days
        if days_left >= 0:
            cooldowns.append(
                Cooldown(
                    creator_id=row["creator_id"],
                    creator_name=row["creator_name"],
                    brand=row["brand"],
                    category=row["category"],
                    started_at=started,
                    ends_at=ends,
                    days_left=days_left,
                    exposure_id=row["id"],
                )
            )
    return sorted(cooldowns, key=lambda c: (c.ends_at, c.creator_id, c.brand))


def expiring_cooldowns(
    conn: sqlite3.Connection, org_id: int, today: date, within_days: int = 30
) -> list[Cooldown]:
    """Roster cooldowns that end today or within `within_days` days, soonest first: the
    creators who can be pitched to a competitor of that brand soon."""
    return [
        c
        for c in active_cooldowns(conn, org_id, None, today, roster_only=True)
        if c.days_left <= within_days
    ]


def price_tier(median_views_10: int | None, cfg: PricingConfig | None = None) -> PriceTier | None:
    """The creator's size by median views (`pricing.creator_tier`); None without views."""
    if median_views_10 is None:
        return None
    return cast(PriceTier, creator_tier(median_views_10, cfg))


def top_age_band(audience: Audience | None) -> AgeBand | None:
    """The age band with the largest share of the audience; a tie goes to the younger band.
    None without an audience or without a share above 0. Labels outside `AgeBand` are
    ignored."""
    if audience is None:
        return None
    shares = audience.age_band_shares
    best: AgeBand | None = None
    for band in AGE_BANDS:
        share = shares.get(band, 0.0)
        if share > 0 and (best is None or share > shares[best]):
            best = band
    return best


def creator_summary(
    conn: sqlite3.Connection,
    creator_id: int,
    today: date,
    pricing: PricingConfig | None = None,
) -> CreatorSummary:
    row = conn.execute(
        "SELECT c.*, e.name AS entity_name,"
        # A video and brand count once, whichever detectors found it (caption and speech).
        " (SELECT COUNT(*) FROM (SELECT DISTINCT COALESCE(b.content_item_id, -b.id), b.brand"
        "   FROM brand_exposures b WHERE b.creator_id = c.id AND b.exposure_type = 'paid_ad'))"
        "   AS paid_exposures_count"
        " FROM creators c LEFT JOIN entities e ON e.id = c.entity_id WHERE c.id = ?",
        (creator_id,),
    ).fetchone()
    audience = parse_audience(row["verified_audience_json"], "verified") or parse_audience(
        row["estimated_audience_json"], "estimated"
    )
    return CreatorSummary(
        id=row["id"],
        name=row["name"],
        entity_id=row["entity_id"],
        entity_name=row["entity_name"],
        is_roster=bool(row["is_roster"]),
        handles=Handles(
            youtube_channel_id=row["youtube_channel_id"],
            youtube_handle=row["youtube_handle"],
            tiktok_handle=row["tiktok_handle"],
            instagram_handle=row["instagram_handle"],
        ),
        avatar_url=row["avatar_url"],
        median_views_10=row["median_views_10"],
        comments_to_views=row["comments_to_views"],
        default_cpm_eur=row["default_cpm_eur"],
        audience_source=row["audience_source"],
        audience=audience,
        index_status=row["index_status"],
        index_error=row["index_error"],
        paid_exposures_count=row["paid_exposures_count"],
        active_cooldowns_count=len(active_cooldowns(conn, row["org_id"], creator_id, today)),
        is_premium=bool(row["is_premium"]),
        base_fee_eur=row["base_fee_eur"],
        refused_categories=_refused(row),
        category_factors=_factors(row),
        content_profile=row["content_profile"],
        platforms=creator_platforms(row),
        price_tier=price_tier(row["median_views_10"], pricing),
        top_age_band=top_age_band(audience),
    )


def check_rules(
    refused: Iterable[str],
    factors: Mapping[str, float],
    stored: Iterable[str] = (),
) -> None:
    """Raises ValueError for a category that is not a shared category, or one that is both
    refused and has its own multiplier. A category in `stored` was saved earlier and may
    since have left categories.yaml: it is not rejected again (it is ignored in pricing)."""
    known = {*load_categories(), *stored}
    refused = list(refused)
    for name in [*refused, *factors]:
        if name not in known:
            raise ValueError(f"Unknown category: {name}")
    for name in refused:
        if name in factors:
            raise ValueError(f"{name} cannot be both refused and have its own multiplier")


def update_creator(
    conn: sqlite3.Connection, org_id: int, creator_id: int, body: CreatorUpdate, today: date
) -> CreatorSummary | None:
    """Sets the creator's details and pricing rules (see `CreatorUpdate` for what a missing or
    null field does). None for a creator outside the organization. Raises ValueError for a
    premium creator with no base fee above 0, an empty name, an unknown category, a category
    both refused and multiplied, or an own brand outside the organization; NameTakenError
    for a name another creator of the organization has."""
    row = conn.execute(
        "SELECT * FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if row is None:
        return None
    sent = body.model_fields_set

    name = row["name"] if body.name is None else body.name.strip()
    if not name:
        raise ValueError("A creator needs a name")
    if name != row["name"]:
        taken = conn.execute(
            "SELECT 1 FROM creators WHERE org_id = ? AND id != ? AND lower(name) = lower(?)",
            (org_id, creator_id, name),
        ).fetchone()
        if taken is not None:
            raise NameTakenError(name)

    entity_id = body.entity_id if "entity_id" in sent else row["entity_id"]
    if "entity_id" in sent and entity_id is not None:
        owned = conn.execute(
            "SELECT 1 FROM entities WHERE id = ? AND org_id = ?", (entity_id, org_id)
        ).fetchone()
        if owned is None:
            raise ValueError("Unknown own brand")

    is_roster = bool(row["is_roster"]) if body.is_roster is None else body.is_roster
    is_premium = bool(row["is_premium"]) if body.is_premium is None else body.is_premium
    fee = row["base_fee_eur"] if body.base_fee_eur is None else body.base_fee_eur
    if is_premium and (fee is None or fee <= 0):
        raise ValueError("A premium creator needs a base fee above 0")
    cpm = body.default_cpm_eur if "default_cpm_eur" in sent else row["default_cpm_eur"]

    refused = _refused(row) if body.refused_categories is None else body.refused_categories
    refused = list(dict.fromkeys(refused))
    factors = _factors(row) if body.category_factors is None else dict(body.category_factors)
    if body.refused_categories is not None or body.category_factors is not None:
        # Rules the request does not send are not validated: a stored category that has left
        # categories.yaml must not block a rename.
        check_rules(refused, factors, [*_refused(row), *_factors(row)])

    conn.execute(
        "UPDATE creators SET name = ?, entity_id = ?, is_roster = ?, is_premium = ?,"
        " base_fee_eur = ?, default_cpm_eur = ?, refused_categories_json = ?,"
        " category_factors_json = ? WHERE id = ?",
        (
            name,
            entity_id,
            int(is_roster),
            int(is_premium),
            fee,
            cpm,
            json.dumps(refused),
            json.dumps(factors),
            creator_id,
        ),
    )
    conn.commit()
    return creator_summary(conn, creator_id, today)


def list_creator_summaries(
    conn: sqlite3.Connection, org_id: int, is_roster: bool | None, today: date
) -> list[CreatorSummary]:
    """The org's creators, roster first, then by name."""
    sql = "SELECT id FROM creators WHERE org_id = ?"
    params: list[int] = [org_id]
    if is_roster is not None:
        sql += " AND is_roster = ?"
        params.append(int(is_roster))
    rows = conn.execute(sql + " ORDER BY is_roster DESC, name COLLATE NOCASE, id", params)
    pricing = load_pricing()  # once per request, not once per creator
    return [creator_summary(conn, r["id"], today, pricing) for r in rows.fetchall()]


EXPOSURE_SELECT = (
    "SELECT b.*, c.name AS creator_name, ci.platform, ci.url AS post_url, ci.external_id,"
    " ci.is_story, ci.captured_at"
    " FROM brand_exposures b JOIN creators c ON c.id = b.creator_id"
    " JOIN content_items ci ON ci.id = b.content_item_id"
)
"""A ledger row with its creator and post, for `exposure_from_row`. Add the WHERE clause."""


def exposure_from_row(r: sqlite3.Row, media_base: str) -> Exposure:
    """Maps an `EXPOSURE_SELECT` row. `media_base` is the app's base URL, ending in `/`."""
    return Exposure(
        id=r["id"],
        creator_id=r["creator_id"],
        creator_name=r["creator_name"],
        content_item_id=r["content_item_id"],
        brand=r["brand"],
        category=r["category"],
        exposure_type=r["exposure_type"],
        platform=r["platform"],
        post_url=r["post_url"],
        external_id=r["external_id"],
        posted_at=r["posted_at"],
        timestamp_sec=r["timestamp_sec"],
        evidence_url=r["evidence_url"] or r["post_url"],
        evidence_frame_url=(
            media_base + r["evidence_frame_path"] if r["evidence_frame_path"] else None
        ),
        matched_text=r["matched_text"],
        confidence=r["confidence"],
        in_catalog=bool(r["in_catalog"]),
        is_story=bool(r["is_story"]),
        captured_at=r["captured_at"],
    )


def list_exposures(
    conn: sqlite3.Connection, org_id: int, creator_id: int, media_base: str
) -> list[Exposure]:
    """The creator's ledger rows with their post, newest first. `media_base` is the app's
    base URL, ending in `/`."""
    rows = conn.execute(
        EXPOSURE_SELECT
        + " WHERE c.org_id = ? AND b.creator_id = ? ORDER BY b.posted_at DESC, b.id DESC",
        (org_id, creator_id),
    ).fetchall()
    return [exposure_from_row(r, media_base) for r in rows]


def posts_per_week(conn: sqlite3.Connection, creator_id: int) -> float | None:
    """(n − 1) posts per span over the 10 most recent dated posts, in weeks. `None` with fewer
    than 2 posts or a zero span."""
    rows = conn.execute(
        "SELECT posted_at FROM content_items WHERE creator_id = ? AND posted_at IS NOT NULL"
        " ORDER BY posted_at DESC LIMIT ?",
        (creator_id, RECENT_POSTS),
    ).fetchall()
    if len(rows) < 2:
        return None
    newest = datetime.fromisoformat(rows[0]["posted_at"])
    oldest = datetime.fromisoformat(rows[-1]["posted_at"])
    span_days = (newest - oldest).total_seconds() / 86400
    if span_days <= 0:
        return None
    return round((len(rows) - 1) / (span_days / 7), 1)


def watch_reasons_for(conn: sqlite3.Connection, org_id: int, creator_id: int) -> list[WatchReason]:
    """Why the org watches this creator: the reasons of its watchlist candidate, newest first."""
    rows = conn.execute(
        "SELECT r.* FROM watch_reasons r JOIN watch_candidates c ON c.id = r.candidate_id"
        " WHERE c.org_id = ? AND c.creator_id = ? ORDER BY r.seen_on DESC, r.id",
        (org_id, creator_id),
    )
    return [
        WatchReason(
            source=r["source"],
            text=r["text"],
            evidence_url=r["evidence_url"],
            seen_on=date.fromisoformat(r["seen_on"]),
        )
        for r in rows
    ]


def get_creator_profile(
    conn: sqlite3.Connection, org_id: int, creator_id: int, media_base: str, today: date
) -> CreatorProfile | None:
    """`None` when the creator is not in the org."""
    # Imported here: creator_pricing imports this module (and orgs, which imports it too).
    from app.services.creator_pricing import org_pricing, pricing_view

    row = conn.execute(
        "SELECT * FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if row is None:
        return None
    summary = creator_summary(conn, creator_id, today)
    count = conn.execute(
        "SELECT COUNT(*) FROM content_items WHERE creator_id = ?", (creator_id,)
    ).fetchone()[0]
    return CreatorProfile(
        creator=summary,
        metrics=CreatorMetrics(
            median_views_10=summary.median_views_10,
            comments_to_views=summary.comments_to_views,
            posts_per_week=posts_per_week(conn, creator_id),
            content_items_count=count,
        ),
        estimated_audience=parse_audience(row["estimated_audience_json"], "estimated"),
        verified_audience=parse_audience(row["verified_audience_json"], "verified"),
        tone_summary=row["tone_summary"],
        exposures=list_exposures(conn, org_id, creator_id, media_base),
        cooldowns=active_cooldowns(conn, org_id, creator_id, today),
        watch_reasons=watch_reasons_for(conn, org_id, creator_id),
        pricing=pricing_view(
            row["median_views_10"],
            row["default_cpm_eur"],
            creator_terms(row),
            (),
            org_pricing(conn, org_id),
        ),
    )


def parse_audience(raw: str | None, source: AudienceSource) -> Audience | None:
    """A stored audience column, or None when it is empty or unreadable."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        return Audience.model_validate({**data, "source": source})
    except (ValueError, ValidationError):
        return None
