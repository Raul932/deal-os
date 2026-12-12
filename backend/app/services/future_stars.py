"""Future Stars (#96): the org's outside creators ranked by deterministic momentum and rated
for brand safety. The model only returns flags with quotes; code checks every quote and
computes every number."""

import sqlite3
import statistics
from collections.abc import Sequence
from datetime import date, timedelta

from app.config import FutureStarsConfig
from app.models.schemas import Momentum, Platform
from app.services.creators import local_day

PLATFORM_ORDER: tuple[Platform, ...] = ("youtube", "tiktok", "instagram")


# --- Momentum -------------------------------------------------------------------------


def momentum_views(
    conn: sqlite3.Connection, creator_id: int, today: date, cfg: FutureStarsConfig
) -> tuple[Platform | None, list[int]]:
    """Views of the main platform's eligible posts, newest first. Eligible: dated, with views,
    and at least `min_post_age_days` old (fresh posts are still collecting views). The main
    platform has the most eligible posts; ties go by `PLATFORM_ORDER`."""
    rows = conn.execute(
        "SELECT platform, posted_at, views FROM content_items"
        " WHERE creator_id = ? AND posted_at IS NOT NULL AND views IS NOT NULL"
        " ORDER BY posted_at DESC, id DESC",
        (creator_id,),
    ).fetchall()
    last_day = today - timedelta(days=cfg.min_post_age_days)
    by_platform: dict[Platform, list[int]] = {p: [] for p in PLATFORM_ORDER}
    for r in rows:
        if r["platform"] in by_platform and local_day(r["posted_at"]) <= last_day:
            by_platform[r["platform"]].append(int(r["views"]))
    main = max(PLATFORM_ORDER, key=lambda p: (len(by_platform[p]), -PLATFORM_ORDER.index(p)))
    if not by_platform[main]:
        return None, []
    return main, by_platform[main]


def compute_momentum(
    views: Sequence[int],
    posts_per_week: float | None,
    comments_to_views: float | None,
    cfg: FutureStarsConfig,
) -> Momentum | None:
    """Median views of the newest `window_posts` posts against the window before them, plus
    capped cadence and engagement. `None` with fewer than `min_posts` posts or a previous
    median of 0 (not enough data, never a division error)."""
    if len(views) < cfg.min_posts:
        return None
    w = cfg.window_posts
    newest = round(statistics.median(views[:w]))
    previous = round(statistics.median(views[w : 2 * w]))
    if previous == 0:
        return None
    growth = newest / previous - 1
    cadence = min((posts_per_week or 0) / cfg.cadence_target_per_week, 1)
    engagement = min((comments_to_views or 0) / cfg.engagement_target, 1)
    weights = cfg.weights
    score = weights.growth * growth + weights.cadence * cadence + weights.engagement * engagement
    return Momentum(
        score=round(score, 4),
        growth_pct=round(growth * 100, 1),
        newest_median_views=newest,
        previous_median_views=previous,
        posts_per_week=posts_per_week,
        comments_to_views=comments_to_views,
    )
