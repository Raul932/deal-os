"""Future Stars (#96): momentum, ledger reasons, the brand-safety check and the stored run."""

import sqlite3
from datetime import date, datetime, timedelta

from app.config import load_pricing
from app.models.schemas import CreatorCreate, Organization, Platform
from app.services.future_stars import compute_momentum, momentum_views
from app.services.orgs import add_creator

CFG = load_pricing().future_stars
TODAY = date(2026, 12, 12)
_items = 0


def outside(conn: sqlite3.Connection, org: Organization, name: str, roster: bool = False) -> int:
    return add_creator(conn, org.id, CreatorCreate(name=name, is_roster=roster))[0].id


def add_item(
    conn: sqlite3.Connection,
    creator_id: int,
    platform: Platform,
    day: date | None,
    views: int | None,
    caption: str | None = None,
    comments: int | None = None,
) -> str:
    """One post at noon of `day`; returns its URL."""
    global _items
    _items += 1
    url = f"https://www.{platform}.com/post/{_items}"
    posted_at = None if day is None else datetime(day.year, day.month, day.day, 12).isoformat()
    conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, caption, posted_at,"
        " views, comments_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (creator_id, platform, f"x{_items}", url, caption, posted_at, views, comments),
    )
    conn.commit()
    return url


def add_series(
    conn: sqlite3.Connection, creator_id: int, views: list[int], platform: Platform = "tiktok"
) -> None:
    """`views` newest first, one post a day from 5 days ago backwards."""
    for offset, v in enumerate(views):
        add_item(conn, creator_id, platform, TODAY - timedelta(days=5 + offset), v)


# --- Momentum -------------------------------------------------------------------------


def test_momentum_hand_calculation() -> None:
    m = compute_momentum([200_000] * 5 + [100_000] * 5, None, None, CFG)
    assert m is not None
    assert m.growth_pct == 100.0
    assert (m.newest_median_views, m.previous_median_views) == (200_000, 100_000)
    assert m.score == 0.6


def test_momentum_full_score() -> None:
    m = compute_momentum([200_000] * 5 + [100_000] * 5, 6.0, 0.02, CFG)
    assert m is not None and m.score == 1.0


def test_fewer_than_min_posts_is_none() -> None:
    assert compute_momentum([100] * 9, None, None, CFG) is None


def test_previous_median_zero_is_none() -> None:
    assert compute_momentum([10] * 5 + [0] * 5, None, None, CFG) is None


def test_momentum_views_skips_fresh_and_viewless_posts(
    conn: sqlite3.Connection, org: Organization
) -> None:
    c = outside(conn, org, "Ana")
    add_item(conn, c, "tiktok", TODAY - timedelta(days=1), 999)
    add_item(conn, c, "tiktok", TODAY - timedelta(days=4), None)
    add_item(conn, c, "tiktok", None, 777)
    add_series(conn, c, [300, 200, 100])
    assert momentum_views(conn, c, TODAY, CFG) == ("tiktok", [300, 200, 100])


def test_momentum_views_uses_main_platform(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_series(conn, c, list(range(1200, 0, -100)))
    add_series(conn, c, [5_000_000] * 3, platform="youtube")
    platform, views = momentum_views(conn, c, TODAY, CFG)
    assert platform == "tiktok" and len(views) == 12


def test_momentum_views_none_without_posts(conn: sqlite3.Connection, org: Organization) -> None:
    assert momentum_views(conn, outside(conn, org, "Ana"), TODAY, CFG) == (None, [])
