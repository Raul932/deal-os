"""Future Stars (#96): the org's outside creators ranked by deterministic momentum and rated
for brand safety. The model only returns flags with quotes; code checks every quote and
computes every number."""

import sqlite3
import statistics
from collections.abc import Sequence
from datetime import date, timedelta

from app.config import FutureStarsConfig
from app.models.schemas import AdReason, Momentum, Platform
from app.services.creators import EXPOSURE_SELECT, exposure_from_row, local_day
from app.services.severity import SAFETY_HARD_CONFIDENCE, SAFETY_WINDOW_DAYS, age_days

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


# --- Ledger reasons -------------------------------------------------------------------


def ledger_reasons(
    conn: sqlite3.Connection, org_id: int, creator_id: int, today: date, cfg: FutureStarsConfig
) -> tuple[list[AdReason], list[AdReason]]:
    """(reasons against, reasons in favour) from the evidence ledger, each with its post URL
    and ledger row. Against: `safety_risk` rows and paid posts in restricted categories
    within the safety window. In favour: one reason per brand that already paid the creator
    outside the restricted categories (newest post), at any age."""
    rows = conn.execute(
        EXPOSURE_SELECT + " WHERE b.creator_id = ? AND c.org_id = ?"
        " AND b.exposure_type IN ('safety_risk', 'paid_ad')"
        " ORDER BY b.posted_at DESC, b.id DESC",
        (creator_id, org_id),
    ).fetchall()
    against: list[AdReason] = []
    favour: dict[str, AdReason] = {}
    for row in rows:
        e = exposure_from_row(row, "")
        age = age_days(e.posted_at, today)
        recent = age <= SAFETY_WINDOW_DAYS
        if e.exposure_type == "safety_risk":
            if recent:
                hard = (e.confidence or 0.0) >= SAFETY_HARD_CONFIDENCE
                against.append(
                    AdReason(
                        kind="safety_risk",
                        level="no" if hard else "caution",
                        text=f"Safety risk ({e.category}) in a post {age} days ago",
                        post_url=e.post_url,
                        quote=e.matched_text,
                        exposure_id=e.id,
                    )
                )
        elif e.category in cfg.restricted_categories:
            if recent:
                against.append(
                    AdReason(
                        kind="restricted_paid",
                        level="caution",
                        text=f"Paid {e.brand} post ({e.category}) {age} days ago",
                        post_url=e.post_url,
                        exposure_id=e.id,
                        brand=e.brand,
                    )
                )
        elif e.brand not in favour:
            favour[e.brand] = AdReason(
                kind="paid_brand",
                level="favour",
                text=f"Already paid by {e.brand}",
                post_url=e.post_url,
                exposure_id=e.id,
                brand=e.brand,
            )
    return against, list(favour.values())
