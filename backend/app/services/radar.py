"""Market Radar storage: a scan's campaigns and opportunities, saved with IDs that survive a
re-scan, and the feed the radar endpoints read."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from pydantic import TypeAdapter

from app.models.schemas import (
    BudgetTier,
    Campaign,
    CampaignCreator,
    Exposure,
    Opportunity,
    OpportunityKind,
    ScorePart,
    Sponsor,
)
from app.services.brand_contacts import best_contact
from app.services.brand_outreach import OutreachIndex, outreach_in, outreach_index
from app.services.creators import EXPOSURE_SELECT, exposure_from_row
from app.services.orgs import catalog_by_id, match_sponsor

_CREATORS = TypeAdapter(list[CampaignCreator])
_PARTS = TypeAdapter(list[ScorePart])


@dataclass
class CampaignDraft:
    """A campaign found by a scan, before it is saved."""

    brand: str
    category: str
    creators: list[CampaignCreator]  # ordered by views desc, then name
    first_seen: date
    last_seen: date
    total_views: int | None  # None: no post has known views
    est_spend_eur: float | None  # None: the spend is unknown, never 0
    exposure_ids: list[int]  # sorted
    angle_summary: str = ""
    key_messages: list[str] = field(default_factory=list[str])
    views_estimated: bool = False  # total_views include follower-based estimates (#114)
    post_count: int = 0  # paid posts in the cluster (#158)
    spend_is_floor: bool = False  # no creator price known: est_spend_eur is the tier floor (#158)


@dataclass(frozen=True)
class OpportunityDraft:
    """A competitor of a campaign brand, scored, before it is saved."""

    campaign_index: int  # index into the scan's list of CampaignDraft
    brand: str
    category: str
    is_active: bool
    budget_tier: BudgetTier
    score: float
    why_now: str
    est_budget_eur: float | None  # the campaign's spend; None when unknown
    campaign_brand_is_partner: bool
    kind: OpportunityKind = "competitor"  # same_brand: pitch the campaign brand itself (#114)
    score_parts: list[ScorePart] = field(default_factory=list[ScorePart])  # #158


def _match_existing(
    existing: Sequence[sqlite3.Row], draft: CampaignDraft, taken: set[int]
) -> int | None:
    """The id of the org's stored campaign of the same brand that shares a ledger row with the
    draft and is not yet claimed in this scan."""
    wanted = set(draft.exposure_ids)
    for row in existing:
        if row["id"] in taken or row["brand"] != draft.brand:
            continue
        if wanted & set(json.loads(row["exposure_ids_json"])):
            return row["id"]
    return None


def _upsert_campaign(
    conn: sqlite3.Connection,
    org_id: int,
    draft: CampaignDraft,
    existing: Sequence[sqlite3.Row],
    taken: set[int],
) -> int:
    """Inserts the draft, or updates the org's stored campaign of the same brand that shares a
    ledger row with it and is not in `taken`; returns the campaign id. Marks it current."""
    values = (
        draft.brand,
        draft.category,
        json.dumps([c.creator_id for c in draft.creators]),
        draft.first_seen.isoformat(),
        draft.last_seen.isoformat(),
        draft.total_views,
        draft.est_spend_eur,
        draft.angle_summary,
        json.dumps(draft.key_messages),
        json.dumps(draft.exposure_ids),
        _CREATORS.dump_json(draft.creators).decode(),
        int(draft.views_estimated),
        int(draft.spend_is_floor),
    )
    found = _match_existing(existing, draft, taken)
    if found is None:
        cur = conn.execute(
            "INSERT INTO campaigns (brand, category, creator_ids_json, first_seen,"
            " last_seen, total_views, est_spend_eur, angle_summary, key_messages_json,"
            " exposure_ids_json, creators_json, views_estimated, spend_is_floor, org_id,"
            " is_current) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (*values, org_id),
        )
        assert cur.lastrowid is not None
        return cur.lastrowid
    conn.execute(
        "UPDATE campaigns SET brand = ?, category = ?, creator_ids_json = ?,"
        " first_seen = ?, last_seen = ?, total_views = ?, est_spend_eur = ?,"
        " angle_summary = ?, key_messages_json = ?, exposure_ids_json = ?,"
        " creators_json = ?, views_estimated = ?, spend_is_floor = ?, is_current = 1"
        " WHERE id = ? AND org_id = ?",
        (*values, found, org_id),
    )
    return found


def _upsert_opportunity(
    conn: sqlite3.Connection, org_id: int, campaign_id: int, o: OpportunityDraft
) -> None:
    """Inserts the opportunity, or updates the one of the same campaign and brand (its id
    stays, so offers built from it stay linked)."""
    conn.execute(
        "INSERT INTO opportunities (org_id, campaign_id, brand, category, is_active,"
        " budget_tier, score, why_now, est_budget_eur, campaign_brand_is_partner, kind,"
        " score_parts_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (campaign_id, brand) DO UPDATE SET category = excluded.category,"
        " is_active = excluded.is_active, budget_tier = excluded.budget_tier,"
        " score = excluded.score, why_now = excluded.why_now,"
        " est_budget_eur = excluded.est_budget_eur,"
        " campaign_brand_is_partner = excluded.campaign_brand_is_partner,"
        " kind = excluded.kind, score_parts_json = excluded.score_parts_json",
        (
            org_id,
            campaign_id,
            o.brand,
            o.category,
            int(o.is_active),
            o.budget_tier,
            o.score,
            o.why_now,
            o.est_budget_eur or 0.0,  # unknown is read back from the campaign
            int(o.campaign_brand_is_partner),
            o.kind,
            _PARTS.dump_json(o.score_parts).decode(),
        ),
    )


def _existing_campaigns(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    if not conn.in_transaction:
        # Take the write lock before reading, so overlapping saves run one after the other
        # and the second sees the first one's rows.
        conn.execute("BEGIN IMMEDIATE")
    return conn.execute(
        "SELECT id, brand, exposure_ids_json FROM campaigns WHERE org_id = ? ORDER BY id",
        (org_id,),
    ).fetchall()


def _upsert_all(
    conn: sqlite3.Connection,
    org_id: int,
    drafts: Sequence[CampaignDraft],
    opportunities: Sequence[OpportunityDraft],
    existing: Sequence[sqlite3.Row],
) -> tuple[list[int], dict[int, set[str]]]:
    """The campaign id of each draft, and per campaign the brands of its opportunities."""
    ids: list[int] = []
    for draft in drafts:
        ids.append(_upsert_campaign(conn, org_id, draft, existing, set(ids)))
    kept: dict[int, set[str]] = {campaign_id: set() for campaign_id in ids}
    for o in opportunities:
        campaign_id = ids[o.campaign_index]
        kept[campaign_id].add(o.brand)
        _upsert_opportunity(conn, org_id, campaign_id, o)
    return ids, kept


def _drop_other_opportunities(conn: sqlite3.Connection, kept: dict[int, set[str]]) -> None:
    for campaign_id, brands in kept.items():
        marks = ",".join("?" * len(brands))
        conn.execute(
            f"DELETE FROM opportunities WHERE campaign_id = ? AND brand NOT IN ({marks})",
            (campaign_id, *sorted(brands)),
        )


def _retire_campaign(conn: sqlite3.Connection, campaign_id: int) -> None:
    """Deletes the campaign with its opportunities, unless an offer refers to it: then it is
    kept, hidden."""
    conn.execute("DELETE FROM opportunities WHERE campaign_id = ?", (campaign_id,))
    referenced = conn.execute(
        "SELECT 1 FROM offers WHERE source_campaign_id = ? LIMIT 1", (campaign_id,)
    ).fetchone()
    if referenced:
        conn.execute("UPDATE campaigns SET is_current = 0 WHERE id = ?", (campaign_id,))
    else:
        conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))


def save_scan(
    conn: sqlite3.Connection,
    org_id: int,
    drafts: Sequence[CampaignDraft],
    opportunities: Sequence[OpportunityDraft],
) -> list[int]:
    """Replaces the org's radar feed with a scan's results, in one transaction, and returns the
    campaign id of each draft. A campaign that shares a ledger row with a stored campaign of the
    same brand keeps that id, and its opportunities keep theirs (upsert on campaign and brand),
    so offers built from them stay linked. A stored campaign the scan no longer finds is deleted
    with its opportunities, unless an offer refers to it: then it is kept, hidden."""
    with conn:
        existing = _existing_campaigns(conn, org_id)
        ids, kept = _upsert_all(conn, org_id, drafts, opportunities, existing)
        for row in existing:
            if row["id"] not in ids:
                _retire_campaign(conn, row["id"])
        _drop_other_opportunities(conn, kept)
    return ids


def save_campaigns(
    conn: sqlite3.Connection,
    org_id: int,
    drafts: Sequence[CampaignDraft],
    opportunities: Sequence[OpportunityDraft],
) -> list[int]:
    """Adds or updates these campaigns and their opportunities, in one transaction, and leaves
    the rest of the org's radar feed as it is (#199: one analyzed post). Matching and ids work
    as in `save_scan`, so the next scan keeps them. Each campaign's opportunities become the
    given ones, and a stored campaign of the same brand that they absorb is retired."""
    with conn:
        existing = _existing_campaigns(conn, org_id)
        ids, kept = _upsert_all(conn, org_id, drafts, opportunities, existing)
        _drop_other_opportunities(conn, kept)
        # A stored campaign of the same brand whose ledger rows are all inside a saved draft
        # is absorbed by it: retire it as a full scan does, so the feed has no duplicate.
        covered: dict[str, set[int]] = {}
        for draft in drafts:
            covered.setdefault(draft.brand, set()).update(draft.exposure_ids)
        for row in existing:
            if row["id"] in ids or row["brand"] not in covered:
                continue
            if set(json.loads(row["exposure_ids_json"])) <= covered[row["brand"]]:
                _retire_campaign(conn, row["id"])
    return ids


def campaign_evidence(
    conn: sqlite3.Connection, org_id: int, exposure_ids: Sequence[int], media_base: str
) -> list[Exposure]:
    """The org's ledger rows with these ids, oldest post first."""
    marks = ",".join("?" * len(exposure_ids))
    return [
        exposure_from_row(r, media_base)
        for r in conn.execute(
            EXPOSURE_SELECT
            + f" WHERE b.id IN ({marks}) AND c.org_id = ? ORDER BY b.posted_at, b.id",
            (*exposure_ids, org_id),
        )
    ]


def _campaign_from_row(
    conn: sqlite3.Connection,
    org_id: int,
    row: sqlite3.Row,
    media_base: str,
    sponsors: Sequence[Sponsor],
) -> Campaign:
    exposure_ids: list[int] = json.loads(row["exposure_ids_json"])
    return Campaign(
        id=row["id"],
        brand=row["brand"],
        category=row["category"] or "",
        creators=campaign_creators(row),
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        total_views=row["total_views"],
        est_spend_eur=row["est_spend_eur"],
        est_spend_is_estimate=True,
        views_estimated=bool(row["views_estimated"]),
        spend_is_floor=bool(row["spend_is_floor"]),
        brand_is_partner=_brand_is_partner(sponsors, row["brand"]),
        angle_summary=row["angle_summary"] or "",
        key_messages=json.loads(row["key_messages_json"]),
        evidence=campaign_evidence(conn, org_id, exposure_ids, media_base),
    )


def list_campaigns(conn: sqlite3.Connection, org_id: int, media_base: str) -> list[Campaign]:
    """The org's current campaigns with their ledger rows: the best opportunity score first
    (a campaign without opportunities last), then the newest last post (#166)."""
    rows = conn.execute(
        "SELECT c.* FROM campaigns c WHERE c.org_id = ? AND c.is_current = 1"
        " ORDER BY COALESCE((SELECT MAX(o.score) FROM opportunities o"
        " WHERE o.campaign_id = c.id AND o.org_id = c.org_id), -1) DESC,"
        " c.last_seen DESC, c.id",
        (org_id,),
    ).fetchall()
    sponsors = catalog_by_id(conn, org_id)
    return [_campaign_from_row(conn, org_id, row, media_base, sponsors) for row in rows]


def get_campaign(
    conn: sqlite3.Connection,
    org_id: int,
    campaign_id: int,
    media_base: str,
    *,
    include_past: bool = False,
) -> Campaign | None:
    """One current campaign of the org, with its ledger rows; None if it is not the org's.
    `include_past` also finds a campaign a re-scan replaced but an offer still points to."""
    current = "" if include_past else " AND is_current = 1"
    row = conn.execute(
        "SELECT * FROM campaigns WHERE id = ? AND org_id = ?" + current, (campaign_id, org_id)
    ).fetchone()
    if row is None:
        return None
    return _campaign_from_row(conn, org_id, row, media_base, catalog_by_id(conn, org_id))


_OPPORTUNITY_SELECT = (
    "SELECT o.*, c.brand AS campaign_brand, c.est_spend_eur AS campaign_spend,"
    " c.spend_is_floor AS campaign_spend_is_floor"
    " FROM opportunities o"
    " JOIN campaigns c ON c.id = o.campaign_id"
    " WHERE o.org_id = ? AND c.org_id = ? AND c.is_current = 1"
)


def _brand_is_partner(catalog: Sequence[Sponsor], brand: str) -> bool:
    """Whether the catalog marks `brand` an ecosystem partner now, not at scan time (#166)."""
    sponsor = match_sponsor(catalog, brand)
    return bool(sponsor and sponsor.is_ecosystem_partner)


def _opportunity_from_row(
    conn: sqlite3.Connection,
    r: sqlite3.Row,
    outreach: tuple[OutreachIndex, Sequence[Sponsor]] | None = None,
) -> Opportunity:
    # The feed reads the outreach log once and passes it in; a single opportunity reads it itself.
    index, catalog = outreach if outreach is not None else outreach_index(conn, r["org_id"])
    return Opportunity(
        id=r["id"],
        campaign_id=r["campaign_id"],
        campaign_brand=r["campaign_brand"],
        campaign_brand_is_partner=_brand_is_partner(catalog, r["campaign_brand"]),
        brand=r["brand"],
        category=r["category"],
        is_active=bool(r["is_active"]),
        budget_tier=r["budget_tier"],
        score=r["score"],
        why_now=r["why_now"],
        est_budget_eur=None if r["campaign_spend"] is None else r["est_budget_eur"],
        kind=r["kind"],
        contact=best_contact(conn, r["org_id"], r["brand"]),
        last_outreach=outreach_in(index, catalog, r["brand"]),
        score_parts=_PARTS.validate_json(r["score_parts_json"]),
        budget_is_floor=bool(r["campaign_spend_is_floor"]),
    )


def list_opportunities(conn: sqlite3.Connection, org_id: int) -> list[Opportunity]:
    """The org's opportunities on current campaigns, best score first."""
    rows = conn.execute(
        _OPPORTUNITY_SELECT + " ORDER BY o.score DESC, o.id", (org_id, org_id)
    ).fetchall()
    outreach = outreach_index(conn, org_id)
    return [_opportunity_from_row(conn, r, outreach) for r in rows]


def campaign_opportunity(
    conn: sqlite3.Connection, org_id: int, campaign_id: int, brand: str | None
) -> Opportunity | None:
    """The org's opportunity on this campaign for `brand`, or its best-scoring one when no
    brand is given. None when there is no such opportunity."""
    sql = _OPPORTUNITY_SELECT + " AND o.campaign_id = ?"
    params: tuple[int | str, ...] = (org_id, org_id, campaign_id)
    if brand is not None:
        sql += " AND o.brand = ?"
        params = (*params, brand)
    row = conn.execute(sql + " ORDER BY o.score DESC, o.id LIMIT 1", params).fetchone()
    return _opportunity_from_row(conn, row) if row else None


def get_opportunity(
    conn: sqlite3.Connection, org_id: int, opportunity_id: int
) -> Opportunity | None:
    """The org's opportunity with this id, only while its campaign is current."""
    row = conn.execute(
        _OPPORTUNITY_SELECT + " AND o.id = ?", (org_id, org_id, opportunity_id)
    ).fetchone()
    return _opportunity_from_row(conn, row) if row else None


def get_campaign_row(conn: sqlite3.Connection, org_id: int, campaign_id: int) -> sqlite3.Row | None:
    """The org's stored campaign row, current or hidden."""
    return conn.execute(
        "SELECT * FROM campaigns WHERE org_id = ? AND id = ?", (org_id, campaign_id)
    ).fetchone()


def campaign_creators(row: sqlite3.Row) -> list[CampaignCreator]:
    """A stored campaign's creators with their views, as saved by the scan."""
    return _CREATORS.validate_json(row["creators_json"])
