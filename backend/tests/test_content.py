import json
import sqlite3

from app.models.schemas import CreatorCreate, Organization, Platform
from app.services.content import (
    IngestedPost,
    list_content_items,
    refresh_creator_metrics,
    upsert_content_items,
)
from app.services.orgs import add_creator, create_org


def _creator(conn: sqlite3.Connection, org: Organization, name: str = "Selly") -> int:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name=name))
    return creator.id


def _post(
    n: int,
    views: int | None,
    comments: int | None = None,
    platform: Platform = "youtube",
    hashtags: list[str] | None = None,
) -> IngestedPost:
    return IngestedPost(
        platform=platform,
        external_id=f"{platform}-{n}",
        url=f"https://example.com/{platform}/{n}",
        posted_at=f"2026-01-{n + 1:02d}T10:00:00Z",
        views=views,
        comments_count=comments,
        hashtags=hashtags or [],
    )


def test_upsert_and_rerun(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    posts = [_post(i, 100 * (i + 1), hashtags=["ad", "țară"]) for i in range(3)]
    assert upsert_content_items(conn, cid, posts) == 3
    changed = [p.model_copy(update={"views": 5000 + i}) for i, p in enumerate(posts)]
    assert upsert_content_items(conn, cid, changed) == 3
    rows = conn.execute(
        "SELECT views, hashtags_json FROM content_items WHERE creator_id = ? ORDER BY id", (cid,)
    ).fetchall()
    assert [r["views"] for r in rows] == [5000, 5001, 5002]
    assert json.loads(rows[0]["hashtags_json"]) == ["ad", "țară"]


def test_median_odd_even(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    upsert_content_items(conn, cid, [_post(i, v) for i, v in enumerate([50, 100, 200, 300, 900])])
    assert refresh_creator_metrics(conn, cid)[0] == 200
    upsert_content_items(conn, cid, [_post(5, 400)])
    assert refresh_creator_metrics(conn, cid)[0] == 250
    stored = conn.execute("SELECT median_views_10 FROM creators WHERE id = ?", (cid,)).fetchone()
    assert stored[0] == 250


def test_median_uses_ten_most_recent_across_platforms(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _creator(conn, org)
    youtube = [_post(i, (i + 1) * 100) for i in range(7)]
    tiktok = [_post(i, (i + 1) * 100, platform="tiktok") for i in range(7, 12)]
    upsert_content_items(conn, cid, youtube + tiktok)
    # The 2 oldest (100, 200) are dropped: 300..1200, middle values 700 and 800.
    assert refresh_creator_metrics(conn, cid)[0] == 750


def test_metrics_use_newest_ten(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    posts = [_post(i, i + 1) for i in range(12)]  # views 1..12, newest has 12
    posts.append(_post(20, None))  # newest of all, but no views: ignored
    upsert_content_items(conn, cid, posts)
    # Newest 10 with views are 3..12: middle values 7 and 8.
    assert refresh_creator_metrics(conn, cid)[0] == 8


def test_ratio_skips_missing_comments(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    upsert_content_items(conn, cid, [_post(0, 1000, 10), _post(1, 1000, None), _post(2, 2000, 30)])
    _, ratio = refresh_creator_metrics(conn, cid)
    assert ratio == (10 + 30) / (1000 + 2000)
    stored = conn.execute("SELECT comments_to_views FROM creators WHERE id = ?", (cid,)).fetchone()
    assert stored[0] == ratio


def test_no_posts_gives_null(conn: sqlite3.Connection, org: Organization) -> None:
    assert refresh_creator_metrics(conn, _creator(conn, org)) == (None, None)


def test_org_scope(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    upsert_content_items(conn, cid, [_post(i, 10) for i in range(3)])
    other = create_org(conn, "Other Org")
    assert list_content_items(conn, other.id) == []
    rows = list_content_items(conn, org.id)
    assert [r["external_id"] for r in rows] == ["youtube-2", "youtube-1", "youtube-0"]
    assert len(list_content_items(conn, org.id, cid)) == 3
