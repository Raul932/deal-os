import sqlite3
from datetime import date, datetime, timedelta

from app.config import load_pricing
from app.graphs.radar import PaidPost, cluster_campaigns, load_paid_posts
from app.models.schemas import Organization
from app.services.orgs import create_org
from tests.test_inbound import _creator, add_exposure, add_post  # pyright: ignore[reportPrivateUsage]

TODAY = date(2026, 12, 12)
CFG = load_pricing()
_items = 0


def post(
    creator_id: int,
    day_offset: int,
    brand: str = "Wolt",
    views: int = 1000,
    item: int | None = None,
) -> PaidPost:
    """A paid post `day_offset` days from TODAY (negative = in the past)."""
    global _items
    _items += 1
    content_id = item if item is not None else _items
    return PaidPost(
        content_item_id=content_id,
        exposure_ids=(content_id,),
        creator_id=creator_id,
        brand=brand,
        category="food_delivery",
        day=TODAY + timedelta(days=day_offset),
        views=views,
    )


def test_two_creators_within_21_days_make_one_campaign() -> None:
    clusters = cluster_campaigns([post(1, -10), post(2, -3)], TODAY, CFG)
    assert len(clusters) == 1
    assert clusters[0].creator_ids == frozenset({1, 2})
    assert clusters[0].brand == "Wolt"
    assert (clusters[0].first_day, clusters[0].last_day) == (
        TODAY - timedelta(days=10),
        TODAY - timedelta(days=3),
    )


def test_gap_over_21_days_splits() -> None:
    posts = [post(1, -60), post(2, -55), post(3, -30), post(4, -25)]
    clusters = cluster_campaigns(posts, TODAY, CFG)
    assert [c.creator_ids for c in clusters] == [frozenset({1, 2}), frozenset({3, 4})]


def test_gap_of_exactly_21_days_stays_one_campaign() -> None:
    assert len(cluster_campaigns([post(1, -30), post(2, -9)], TODAY, CFG)) == 1
    assert cluster_campaigns([post(1, -31), post(2, -9)], TODAY, CFG) == []


def test_single_creator_is_not_a_campaign() -> None:
    assert cluster_campaigns([post(1, -10), post(1, -8), post(1, -3)], TODAY, CFG) == []


def test_posts_older_than_window_are_ignored() -> None:
    posts = [post(1, -91), post(2, -80)]
    assert cluster_campaigns(posts, TODAY, CFG) == []
    wide = CFG.model_copy(update={"campaign_window_days": 180})
    assert len(cluster_campaigns(posts, TODAY, wide)) == 1


def test_gap_and_minimum_come_from_config() -> None:
    posts = [post(1, -10), post(2, -3)]
    assert cluster_campaigns(posts, TODAY, CFG.model_copy(update={"campaign_gap_days": 5})) == []
    three = CFG.model_copy(update={"campaign_min_creators": 3})
    assert cluster_campaigns(posts, TODAY, three) == []


def test_brands_cluster_separately() -> None:
    posts = [post(1, -10), post(2, -3, brand="Glovo"), post(3, -4, brand="Glovo")]
    clusters = cluster_campaigns(posts, TODAY, CFG)
    assert [c.brand for c in clusters] == ["Glovo"]


def test_two_detectors_on_one_post_count_once(conn: sqlite3.Connection, org: Organization) -> None:
    selly = _creator(conn, org.id, "Selly")
    when = datetime(2026, 12, 9, 16, 33, 30)
    first = add_exposure(conn, selly, "Wolt", "food_delivery", "paid_ad", when)
    item = conn.execute(
        "SELECT content_item_id FROM brand_exposures WHERE id = ?", (first,)
    ).fetchone()[0]
    cur = conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, confidence, posted_at) VALUES (?, ?, 'Wolt', 'food_delivery',"
        " 'paid_ad', 0.9, ?)",
        (selly, item, when.isoformat()),
    )
    conn.commit()
    posts = load_paid_posts(conn, org.id)
    assert len(posts) == 1
    assert posts[0].exposure_ids == (first, cur.lastrowid)
    assert posts[0].content_item_id == item


def test_load_paid_posts_reads_only_the_org_and_paid_rows(
    conn: sqlite3.Connection, org: Organization
) -> None:
    selly = _creator(conn, org.id, "Selly")
    when = datetime(2026, 12, 1, 10, 0)
    add_exposure(conn, selly, "Wolt", "food_delivery", "organic_visual", when)
    other = create_org(conn, "Other Org")
    stranger = _creator(conn, other.id, "Stranger")
    add_exposure(conn, stranger, "Wolt", "food_delivery", "paid_ad", when)
    for stamp in ("2026-12-09T16:33:30.000Z", "2026-11-21T23:11:38Z"):
        item = add_post(conn, selly, when)
        conn.execute("UPDATE content_items SET views = NULL WHERE id = ?", (item,))
        conn.execute(
            "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
            " exposure_type, confidence, posted_at) VALUES (?, ?, 'Wolt', 'food_delivery',"
            " 'paid_ad', 0.9, ?)",
            (selly, item, stamp),
        )
    conn.commit()
    posts = load_paid_posts(conn, org.id)
    assert {p.creator_id for p in posts} == {selly}
    assert len(posts) == 2
    assert all(p.views == 0 for p in posts)
    assert sorted(p.day.month for p in posts) == [11, 12]
