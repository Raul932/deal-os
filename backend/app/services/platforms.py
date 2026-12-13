"""Which platforms a creator is on, and their main one (#131). Deliverables use both: a creator is
offered only formats of platforms they have a handle for, and their price buys one post in the
main format of their main platform. The funnel role (Part G) reuses `main_platform`."""

import sqlite3
from collections import Counter
from typing import cast, get_args

from app.config import Platform, PricingConfig, load_pricing
from app.models.schemas import Deliverable, DeliverableFormat, FormatOption
from app.services.pricing import format_share

PLATFORM_ORDER: tuple[Platform, ...] = get_args(Platform)  # youtube, tiktok, instagram
RECENT_POSTS = 10


def creator_platforms(row: sqlite3.Row) -> list[Platform]:
    """The platforms the creator has a handle for, in the order youtube, tiktok, instagram.
    YouTube counts with either a channel id or a handle."""
    keys = row.keys()

    def has(column: str) -> bool:
        return column in keys and bool((row[column] or "").strip())

    found: list[Platform] = []
    if has("youtube_channel_id") or has("youtube_handle"):
        found.append("youtube")
    if has("tiktok_handle"):
        found.append("tiktok")
    if has("instagram_handle"):
        found.append("instagram")
    return found


def main_platform(
    conn: sqlite3.Connection, creator_id: int, *, single_handle_only: bool = False
) -> Platform | None:
    """The platform most of the creator's 10 newest indexed posts are on; a tie goes to the
    first in the order youtube, tiktok, instagram. With no posts, the first platform they have
    a handle for; with neither, None. With `single_handle_only`, no posts and more than one
    handle gives None too: the handle order is a guess, not a main platform."""
    rows = conn.execute(
        "SELECT platform FROM content_items WHERE creator_id = ?"
        " ORDER BY posted_at IS NULL, posted_at DESC, id DESC LIMIT ?",
        (creator_id, RECENT_POSTS),
    ).fetchall()
    counts = Counter(str(r["platform"]) for r in rows if r["platform"] in PLATFORM_ORDER)
    if counts:
        top = max(counts.values())
        return next(p for p in PLATFORM_ORDER if counts[p] == top)
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
    handles = creator_platforms(row) if row is not None else []
    if single_handle_only and len(handles) > 1:
        return None
    return handles[0] if handles else None


def creator_formats(
    platforms: list[Platform], main: Platform | None, cfg: PricingConfig | None = None
) -> list[FormatOption]:
    """Every configured format of a platform the creator is on, in config order, each with its
    share of the creator's price (`format_share`: the main format of `main` is 1.0). The main
    platform counts even without a handle, so the default package is always one of the formats."""
    cfg = cfg or load_pricing()
    on = {*platforms, *([main] if main else [])}
    return [
        FormatOption(format=cast(DeliverableFormat, name), share=format_share(name, main, cfg))
        for name, fmt in cfg.deliverables.formats.items()
        if fmt.platform in on
    ]


def default_deliverables(
    main: Platform | None, price_eur: float, cfg: PricingConfig | None = None
) -> list[Deliverable]:
    """What the creator's price buys: 1 post in the main format of their main platform, at the
    price. Empty without a main platform (no handle and no post)."""
    cfg = cfg or load_pricing()
    fmt = cfg.deliverables.main.get(main) if main else None
    if fmt is None:
        return []
    return [
        Deliverable(
            format=cast(DeliverableFormat, fmt),
            quantity=1,
            share=1.0,
            unit_eur=price_eur,
            total_eur=price_eur,
        )
    ]
