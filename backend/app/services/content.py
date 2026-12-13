"""Ingested posts and the creator metrics computed from them. The only code that writes
`content_items` and `creators.median_views_10` / `creators.comments_to_views`."""

import json
import sqlite3
from collections.abc import Sequence

from pydantic import BaseModel

from app.models.schemas import Platform
from app.services.ad_decision import AdDecision

# Posts kept per creator and platform. Metrics still use the newest 10 (METRICS_SQL).
POSTS_KEPT = 50


class IngestedPost(BaseModel):
    """One post as a platform client returns it, before it is stored."""

    platform: Platform
    external_id: str
    url: str
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] = []
    posted_at: str | None
    views: int | None
    comments_count: int | None
    # Likes at fetch time (#131, the proof run reports them). Not stored in `content_items`.
    likes: int | None = None
    cover_image_url: str | None = None
    is_sponsored: bool = False
    is_story: bool = False  # an Instagram or TikTok story, from the Chrome export (#114)
    ad_decision: AdDecision | None = None  # the Chrome session's ad call, never Layer 1's
    ad_reason: str | None = None
    ad_brand: str | None = None  # brand handle guess for an unconfirmed lead
    captured_at: str | None = None  # when the Chrome session saved a story (#164)


UPSERT_SQL = """
INSERT INTO content_items (creator_id, platform, external_id, url, title, caption,
    hashtags_json, posted_at, views, comments_count, cover_image_url, is_sponsored, is_story,
    ad_decision, ad_reason, ad_brand, captured_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (creator_id, platform, external_id) DO UPDATE SET
    url = excluded.url, title = excluded.title, caption = excluded.caption,
    hashtags_json = excluded.hashtags_json, posted_at = excluded.posted_at,
    views = excluded.views, comments_count = excluded.comments_count,
    cover_image_url = excluded.cover_image_url, is_sponsored = excluded.is_sponsored,
    is_story = excluded.is_story, ad_decision = excluded.ad_decision,
    ad_reason = excluded.ad_reason, ad_brand = excluded.ad_brand,
    captured_at = COALESCE(excluded.captured_at, content_items.captured_at)
"""

# Median and comments-to-views over the 10 most recent posts with views, all platforms
# together. The ratio is a ratio of sums over posts that have both numbers.
METRICS_SQL = """
WITH recent AS (
  SELECT views, comments_count FROM content_items
  WHERE creator_id = :cid AND views IS NOT NULL
  ORDER BY posted_at DESC LIMIT 10),
ranked AS (
  SELECT views, ROW_NUMBER() OVER (ORDER BY views) AS rn, COUNT(*) OVER () AS n FROM recent)
SELECT (SELECT CAST(ROUND(AVG(views)) AS INTEGER) FROM ranked
        WHERE rn IN ((n + 1) / 2, (n + 2) / 2)) AS median,
       (SELECT CAST(SUM(comments_count) AS REAL) / NULLIF(SUM(views), 0) FROM recent
        WHERE comments_count IS NOT NULL) AS ratio
"""


def upsert_content_items(
    conn: sqlite3.Connection, creator_id: int, posts: Sequence[IngestedPost]
) -> int:
    """Inserts or updates each post by (creator, platform, external_id). Returns rows written."""
    conn.executemany(
        UPSERT_SQL,
        [
            (
                creator_id,
                p.platform,
                p.external_id,
                p.url,
                p.title,
                p.caption,
                json.dumps(p.hashtags, ensure_ascii=False),
                p.posted_at,
                p.views,
                p.comments_count,
                p.cover_image_url,
                int(p.is_sponsored),
                int(p.is_story),
                p.ad_decision,
                p.ad_reason,
                p.ad_brand,
                p.captured_at,
            )
            for p in posts
        ],
    )
    conn.commit()
    return len(posts)


def refresh_creator_metrics(
    conn: sqlite3.Connection, creator_id: int
) -> tuple[int | None, float | None]:
    """Computes the median views and comments-to-views ratio and writes them to `creators`."""
    row = conn.execute(METRICS_SQL, {"cid": creator_id}).fetchone()
    median: int | None = row["median"]
    ratio: float | None = row["ratio"]
    conn.execute(
        "UPDATE creators SET median_views_10 = ?, comments_to_views = ? WHERE id = ?",
        (median, ratio, creator_id),
    )
    conn.commit()
    return median, ratio


def list_content_items(
    conn: sqlite3.Connection, org_id: int, creator_id: int | None = None
) -> list[sqlite3.Row]:
    """The organization's posts, newest first, optionally for one creator."""
    sql = (
        "SELECT ci.* FROM content_items ci JOIN creators c ON c.id = ci.creator_id"
        " WHERE c.org_id = ?"
    )
    params: list[int] = [org_id]
    if creator_id is not None:
        sql += " AND ci.creator_id = ?"
        params.append(creator_id)
    return conn.execute(sql + " ORDER BY ci.posted_at DESC", params).fetchall()
