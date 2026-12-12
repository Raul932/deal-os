"""Market Radar: rivals' paid creator posts in the evidence ledger become campaigns, and every
competitor of a campaign brand becomes a ranked opportunity. The step functions stay plain;
`build_radar_graph` wires them into LangGraph as steps."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.config import PricingConfig
from app.services.creators import local_day


@dataclass(frozen=True)
class PaidPost:
    """One post with a paid placement for one brand. Several ledger rows for the same post and
    brand (different detectors) are one post."""

    content_item_id: int
    exposure_ids: tuple[int, ...]
    creator_id: int
    brand: str
    category: str
    day: date
    views: int


@dataclass(frozen=True)
class Cluster:
    brand: str
    posts: tuple[PaidPost, ...]  # sorted by (day, content_item_id)

    @property
    def creator_ids(self) -> frozenset[int]:
        return frozenset(p.creator_id for p in self.posts)

    @property
    def first_day(self) -> date:
        return self.posts[0].day

    @property
    def last_day(self) -> date:
        return self.posts[-1].day


def load_paid_posts(conn: sqlite3.Connection, org_id: int) -> list[PaidPost]:
    """Every `paid_ad` post of the org's creators (roster and watchlist), one per post and
    brand. Ledger rows without a content item are left out: a campaign is made of posts."""
    rows = conn.execute(
        "SELECT b.id, b.content_item_id, b.creator_id, b.brand, b.category, b.posted_at,"
        " ci.views FROM brand_exposures b"
        " JOIN creators c ON c.id = b.creator_id"
        " JOIN content_items ci ON ci.id = b.content_item_id"
        " WHERE c.org_id = ? AND b.exposure_type = 'paid_ad'"
        " ORDER BY b.id",
        (org_id,),
    ).fetchall()
    grouped: dict[tuple[int, str], list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault((row["content_item_id"], row["brand"]), []).append(row)
    posts: list[PaidPost] = []
    for (item, brand), group in grouped.items():
        first = group[0]
        posts.append(
            PaidPost(
                content_item_id=item,
                exposure_ids=tuple(r["id"] for r in group),
                creator_id=first["creator_id"],
                brand=brand,
                category=first["category"],
                day=local_day(first["posted_at"]),
                views=first["views"] or 0,
            )
        )
    return posts


def cluster_campaigns(posts: Sequence[PaidPost], today: date, cfg: PricingConfig) -> list[Cluster]:
    """Posts inside the campaign window, grouped by brand and split wherever two consecutive
    posts are more than `campaign_gap_days` apart. Only clusters with at least
    `campaign_min_creators` distinct creators are campaigns."""
    by_brand: dict[str, list[PaidPost]] = {}
    for p in posts:
        if p.day <= today and (today - p.day).days <= cfg.campaign_window_days:
            by_brand.setdefault(p.brand, []).append(p)
    clusters: list[Cluster] = []
    for brand, brand_posts in by_brand.items():
        brand_posts.sort(key=lambda p: (p.day, p.content_item_id))
        run: list[PaidPost] = [brand_posts[0]]
        for p in brand_posts[1:]:
            if (p.day - run[-1].day).days > cfg.campaign_gap_days:
                clusters.append(Cluster(brand, tuple(run)))
                run = []
            run.append(p)
        clusters.append(Cluster(brand, tuple(run)))
    campaigns = [c for c in clusters if len(c.creator_ids) >= cfg.campaign_min_creators]
    return sorted(campaigns, key=lambda c: (c.brand, c.first_day))
