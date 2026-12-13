"""Unconfirmed leads (#114): items of watchlist creators the Chrome session judged a suspected
ad, with no paid label and no ledger row, grouped by brand. They help a rep decide whom to
call; they are never campaigns and never reach the conflict audit, Build or a pitch.

A rep acts on a lead (#161): "confirm" writes each item to the ledger as `paid_ad` with
detector `rep` and the rep's note, so the next scan clusters it into a campaign; "dismiss"
hides the items. A creator's stories for one brand on one day show as one series row."""

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.config import PricingConfig
from app.models.schemas import LeadEvidence, RadarLead
from app.services.brand_contacts import best_contact
from app.services.creators import local_day
from app.services.detection import UNKNOWN_CATEGORY
from app.services.ledger import UPSERT_SQL
from app.services.media import copy_screenshot
from app.services.orgs import Sponsor, catalog_by_id, fold, match_sponsor

HANDLE = re.compile(r"[a-z0-9._]+")
REP_DETECTOR = "rep"
REP_DEFAULT_NOTE = "Confirmed by a rep"
# The zone the card shows its times in (lib/radar.ts formatTimeRange): a story series is one
# creator's stories of one calendar day in this zone.
SERIES_ZONE = ZoneInfo("Europe/Bucharest")


class LeadNotFoundError(Exception):
    """An item is not a current unconfirmed lead of the org."""


def _display(guess: str) -> str:
    """`@handle` for an account name; a brand name the export gave instead, in title case."""
    return f"@{guess}" if HANDLE.fullmatch(guess) else guess.title()


@dataclass(frozen=True)
class LeadBrand:
    """The brand behind a lead's account handle. `name` is what the ledger stores: the catalog
    name, else the contacts file's brand name, else the handle as the export gave it."""

    name: str
    category: str | None  # the catalog category; None outside the catalog
    in_catalog: bool


class BrandResolver:
    """Resolves lead handles to brands from one read of the org's catalog and one read of the
    contacts file's handles, whatever the number of leads."""

    def __init__(self, conn: sqlite3.Connection, org_id: int) -> None:
        self._catalog: list[Sponsor] = catalog_by_id(conn, org_id)
        self._contact_brand: dict[str, str] = {}
        rows = conn.execute(
            "SELECT h.value AS handle, b.brand FROM brand_contacts b, json_each(b.handles_json) h"
            " WHERE b.org_id = ? ORDER BY b.id",
            (org_id,),
        )
        for row in rows:
            self._contact_brand.setdefault(row["handle"], row["brand"])
        self._seen: dict[str, LeadBrand] = {}

    def __call__(self, handle: str) -> LeadBrand:
        """The catalog brand for `handle`, also through a contacts-file row that lists the
        handle (`tasihomestudio` -> "Tasi Home Studio"); else that row's brand name; else the
        handle."""
        if handle not in self._seen:
            self._seen[handle] = self._resolve(handle)
        return self._seen[handle]

    def _resolve(self, handle: str) -> LeadBrand:
        sponsor = match_sponsor(self._catalog, handle)
        if sponsor is not None:
            return LeadBrand(sponsor.brand, sponsor.category, True)
        named = self._contact_brand.get(handle.strip().lstrip("@").lower())
        if named is None:
            return LeadBrand(handle, None, False)
        sponsor = match_sponsor(self._catalog, named)
        if sponsor is not None:
            return LeadBrand(sponsor.brand, sponsor.category, True)
        return LeadBrand(named, None, False)


def lead_brand(conn: sqlite3.Connection, org_id: int, handle: str) -> LeadBrand:
    """One handle's brand; use `BrandResolver` for many."""
    return BrandResolver(conn, org_id)(handle)


def _leads_sql(extra: str = "") -> str:
    return f"""
SELECT ci.id, ci.platform, ci.external_id, ci.url, ci.posted_at, ci.is_story, ci.ad_reason,
       ci.ad_brand, c.id AS creator_id, c.name AS creator_name
FROM content_items ci JOIN creators c ON c.id = ci.creator_id
WHERE c.org_id = ? AND c.is_roster = 0 AND ci.ad_decision = 'suspected'
  AND ci.ad_brand IS NOT NULL AND ci.posted_at IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM brand_exposures b WHERE b.content_item_id = ci.id
                                    AND b.exposure_type = 'paid_ad')
  AND NOT EXISTS (SELECT 1 FROM lead_dismissals d WHERE d.content_item_id = ci.id
                                    AND d.org_id = c.org_id){extra}
ORDER BY ci.posted_at, ci.id
"""


LEADS_SQL = _leads_sql()


@dataclass
class _Row:
    """One evidence row while grouping: one item, or a creator's story series of one day."""

    day: date
    evidence: LeadEvidence
    ids: list[int]
    last_posted_at: str | None = None


@dataclass
class _Group:
    brand: str
    category: str | None
    contact_key: str
    rows: list[_Row] = field(default_factory=list[_Row])
    series: dict[tuple[int, date], _Row] = field(default_factory=dict[tuple[int, date], _Row])


def _evidence(row: _Row) -> LeadEvidence:
    last = datetime.fromisoformat(row.last_posted_at) if row.last_posted_at else None
    return row.evidence.model_copy(update={"content_item_ids": row.ids, "last_posted_at": last})


def list_leads(
    conn: sqlite3.Connection, org_id: int, today: date, media_base: str, cfg: PricingConfig
) -> list[RadarLead]:
    """The org's unconfirmed leads posted in the last `campaign_window_days` (today included),
    newest last post first, then by brand. A brand in the catalog shows its catalog name and
    category, a brand the contacts file names its name, any other its `@handle`."""
    groups: dict[str, _Group] = {}
    resolve = BrandResolver(conn, org_id)
    for row in conn.execute(LEADS_SQL, (org_id,)).fetchall():
        day = local_day(row["posted_at"])
        if day > today or (today - day).days > cfg.campaign_window_days:
            continue
        handle: str = row["ad_brand"]
        brand = resolve(handle)
        key = fold(brand.name)
        if key not in groups:
            groups[key] = (
                _Group(brand.name, brand.category, brand.name)
                if brand.in_catalog or brand.name != handle
                else _Group(_display(handle), None, handle)
            )
        group = groups[key]
        series_key = (row["creator_id"], local_day(row["posted_at"], SERIES_ZONE))
        if row["is_story"] and series_key in group.series:
            series = group.series[series_key]
            series.ids.append(row["id"])
            series.last_posted_at = row["posted_at"]
            continue
        shot = copy_screenshot(row["platform"], row["external_id"])
        entry = _Row(
            day,
            LeadEvidence(
                content_item_id=row["id"],
                content_item_ids=[row["id"]],
                creator_id=row["creator_id"],
                creator_name=row["creator_name"],
                platform=row["platform"],
                is_story=bool(row["is_story"]),
                url=row["url"],
                posted_at=row["posted_at"],
                reason=row["ad_reason"],
                screenshot_url=media_base + shot if shot else None,
            ),
            [row["id"]],
        )
        group.rows.append(entry)
        if row["is_story"]:
            group.series[series_key] = entry
    leads = [
        RadarLead(
            brand=g.brand,
            category=g.category,
            creators=list(dict.fromkeys(r.evidence.creator_name for r in g.rows)),
            first_seen=g.rows[0].day,
            last_seen=g.rows[-1].day,
            evidence=[_evidence(r) for r in g.rows],
            contact=best_contact(conn, org_id, g.contact_key),
        )
        for g in groups.values()
    ]
    leads.sort(key=lambda lead: lead.brand.lower())
    leads.sort(key=lambda lead: lead.last_seen, reverse=True)
    return leads


def _lead_rows(
    conn: sqlite3.Connection, org_id: int, content_item_ids: Sequence[int]
) -> list[sqlite3.Row]:
    """The org's current lead items with these ids; `LeadNotFoundError` when one is not."""
    wanted = sorted(set(content_item_ids))
    if not wanted:
        return []
    marks = ", ".join("?" for _ in wanted)
    rows = conn.execute(_leads_sql(f"\n  AND ci.id IN ({marks})"), (org_id, *wanted)).fetchall()
    if len(rows) != len(wanted):
        raise LeadNotFoundError
    return rows


def confirm_leads(
    conn: sqlite3.Connection, org_id: int, content_item_ids: Sequence[int], note: str | None
) -> None:
    """Writes each item to the ledger as a `paid_ad` row with detector `rep` and the rep's
    note (a default text without one), so the next scan clusters it into a campaign. Nothing
    is written when one item is not a current lead of the org. Commits."""
    rows = _lead_rows(conn, org_id, content_item_ids)
    text = (note or "").strip() or REP_DEFAULT_NOTE
    resolve = BrandResolver(conn, org_id)
    for row in rows:
        brand = resolve(row["ad_brand"])
        conn.execute(
            UPSERT_SQL,
            (
                row["creator_id"],
                row["id"],
                brand.name,
                brand.category or UNKNOWN_CATEGORY,
                row["url"],
                copy_screenshot(row["platform"], row["external_id"]),
                text,
                1.0,
                row["posted_at"],
                REP_DETECTOR,
                int(brand.in_catalog),
            ),
        ).fetchone()
    conn.commit()


def dismiss_leads(conn: sqlite3.Connection, org_id: int, content_item_ids: Sequence[int]) -> None:
    """Hides the items from the leads, also after a re-import. Nothing is written when one
    item is not a current lead of the org. Commits."""
    rows = _lead_rows(conn, org_id, content_item_ids)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    conn.executemany(
        "INSERT OR IGNORE INTO lead_dismissals (org_id, content_item_id, dismissed_at)"
        " VALUES (?, ?, ?)",
        [(org_id, row["id"], now) for row in rows],
    )
    conn.commit()
