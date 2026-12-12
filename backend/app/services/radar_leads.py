"""Unconfirmed leads (#114): items of watchlist creators the Chrome session judged a suspected
ad, with no paid label and no ledger row, grouped by brand. They help a rep decide whom to
call; they are never campaigns and never reach the conflict audit, Build or a pitch."""

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from app.config import PricingConfig
from app.models.schemas import LeadEvidence, RadarLead
from app.services.brand_contacts import best_contact
from app.services.creators import local_day
from app.services.media import copy_screenshot
from app.services.orgs import find_sponsor, fold

HANDLE = re.compile(r"[a-z0-9._]+")


def _display(guess: str) -> str:
    """`@handle` for an account name; a brand name the export gave instead, in title case."""
    return f"@{guess}" if HANDLE.fullmatch(guess) else guess.title()


LEADS_SQL = """
SELECT ci.id, ci.platform, ci.external_id, ci.url, ci.posted_at, ci.is_story, ci.ad_reason,
       ci.ad_brand, c.id AS creator_id, c.name AS creator_name
FROM content_items ci JOIN creators c ON c.id = ci.creator_id
WHERE c.org_id = ? AND c.is_roster = 0 AND ci.ad_decision = 'suspected'
  AND ci.ad_brand IS NOT NULL AND ci.posted_at IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM brand_exposures b WHERE b.content_item_id = ci.id
                                    AND b.exposure_type = 'paid_ad')
ORDER BY ci.posted_at, ci.id
"""


@dataclass
class _Group:
    brand: str
    category: str | None
    contact_key: str
    evidence: list[tuple[date, LeadEvidence]] = field(
        default_factory=list[tuple[date, LeadEvidence]]
    )


def list_leads(
    conn: sqlite3.Connection, org_id: int, today: date, media_base: str, cfg: PricingConfig
) -> list[RadarLead]:
    """The org's unconfirmed leads posted in the last `campaign_window_days` (today included),
    newest last post first, then by brand. A brand in the catalog shows its catalog name and
    category; any other its `@handle`."""
    groups: dict[str, _Group] = {}
    for row in conn.execute(LEADS_SQL, (org_id,)).fetchall():
        day = local_day(row["posted_at"])
        if day > today or (today - day).days > cfg.campaign_window_days:
            continue
        handle: str = row["ad_brand"]
        sponsor = find_sponsor(conn, org_id, handle)
        key = fold(sponsor.brand) if sponsor else handle.lower()
        if key not in groups:
            groups[key] = (
                _Group(sponsor.brand, sponsor.category, sponsor.brand)
                if sponsor
                else _Group(_display(handle), None, handle)
            )
        shot = copy_screenshot(row["platform"], row["external_id"])
        groups[key].evidence.append(
            (
                day,
                LeadEvidence(
                    content_item_id=row["id"],
                    creator_id=row["creator_id"],
                    creator_name=row["creator_name"],
                    platform=row["platform"],
                    is_story=bool(row["is_story"]),
                    url=row["url"],
                    posted_at=row["posted_at"],
                    reason=row["ad_reason"],
                    screenshot_url=media_base + shot if shot else None,
                ),
            )
        )
    leads = [
        RadarLead(
            brand=g.brand,
            category=g.category,
            creators=list(dict.fromkeys(e.creator_name for _, e in g.evidence)),
            first_seen=g.evidence[0][0],
            last_seen=g.evidence[-1][0],
            evidence=[e for _, e in g.evidence],
            contact=best_contact(conn, org_id, g.contact_key),
        )
        for g in groups.values()
    ]
    leads.sort(key=lambda lead: lead.brand.lower())
    leads.sort(key=lambda lead: lead.last_seen, reverse=True)
    return leads
