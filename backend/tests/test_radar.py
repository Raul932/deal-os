import sqlite3
from datetime import date, datetime, timedelta

from app.config import load_pricing
from app.graphs.radar import (
    Cluster,
    PaidPost,
    cluster_campaigns,
    creator_spend,
    describe_campaign,
    load_paid_posts,
    summarize_campaign,
    summary_source,
)
from app.models.schemas import CampaignSummary, Organization, SponsorCreate
from app.services.orgs import add_sponsor, create_org
from app.services.pricing import creator_price, offer_total
from tests.test_inbound import _creator, add_exposure, add_post  # pyright: ignore[reportPrivateUsage]
from tests.test_llm import FakeClient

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


def paid(
    conn: sqlite3.Connection,
    creator_id: int,
    days_ago: int,
    views: int | None,
    brand: str = "Wolt",
    category: str = "food_delivery",
    caption: str | None = None,
) -> int:
    """A paid exposure on a new post `days_ago` days before TODAY; returns the exposure id."""
    when = datetime(2026, 12, 12, 12, 0) - timedelta(days=days_ago)
    exposure = add_exposure(conn, creator_id, brand, category, "paid_ad", when)
    conn.execute(
        "UPDATE content_items SET views = ?, caption = ? WHERE id ="
        " (SELECT content_item_id FROM brand_exposures WHERE id = ?)",
        (views, caption, exposure),
    )
    conn.commit()
    return exposure


def creator(conn: sqlite3.Connection, org: Organization, name: str, median: int | None) -> int:
    creator_id = _creator(conn, org.id, name)
    conn.execute("UPDATE creators SET median_views_10 = ? WHERE id = ?", (median, creator_id))
    conn.commit()
    return creator_id


def only_cluster(conn: sqlite3.Connection, org: Organization) -> Cluster:
    clusters = cluster_campaigns(load_paid_posts(conn, org.id), TODAY, CFG)
    assert len(clusters) == 1
    return clusters[0]


def test_campaign_facts(conn: sqlite3.Connection, org: Organization) -> None:
    a = creator(conn, org, "Ana", 200_000)
    b = creator(conn, org, "Bogdan", 60_000)
    ids = [paid(conn, a, 10, 400_000), paid(conn, b, 6, 300_000), paid(conn, a, 2, 100_000)]
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert draft.brand == "Wolt"
    assert draft.total_views == 800_000
    assert [(c.name, c.views) for c in draft.creators] == [("Ana", 500_000), ("Bogdan", 300_000)]
    assert draft.est_spend_eur == offer_total(
        [creator_price(200_000, 10), creator_price(60_000, 10)]
    )
    assert draft.est_spend_eur == 2600.0
    assert (draft.first_seen, draft.last_seen) == (date(2026, 12, 2), date(2026, 12, 10))
    assert draft.exposure_ids == sorted(ids)


def test_spend_falls_back_to_post_median_and_null_views_count_zero(
    conn: sqlite3.Connection, org: Organization
) -> None:
    assert creator_spend(None, None, [10_000, 0], CFG) == creator_price(5_000, 8)
    assert creator_spend(None, None, [], CFG) == 0.0
    c = creator(conn, org, "Cezar", None)
    d = creator(conn, org, "Dana", 50_000)
    paid(conn, c, 9, 10_000)
    paid(conn, c, 5, None)
    paid(conn, d, 4, None)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert draft.total_views == 10_000
    assert draft.est_spend_eur == offer_total([creator_price(5_000, 8), creator_price(50_000, 10)])


def test_category_comes_from_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Wolt", category="food_delivery"))
    a = creator(conn, org, "Ana", 1000)
    b = creator(conn, org, "Bogdan", 1000)
    paid(conn, a, 5, 10, category="other")
    paid(conn, b, 4, 10, category="other")
    assert describe_campaign(conn, org.id, only_cluster(conn, org), CFG).category == "food_delivery"


def test_category_outside_catalog_is_the_posts_category(
    conn: sqlite3.Connection, org: Organization
) -> None:
    a = creator(conn, org, "Ana", 1000)
    b = creator(conn, org, "Bogdan", 1000)
    paid(conn, a, 5, 10, category="food_delivery")
    paid(conn, b, 4, 10, category="food_delivery")
    assert describe_campaign(conn, org.id, only_cluster(conn, org), CFG).category == "food_delivery"


def test_summary_source_has_no_views(conn: sqlite3.Connection, org: Organization) -> None:
    a = creator(conn, org, "Ana", 1000)
    b = creator(conn, org, "Bogdan", 1000)
    paid(conn, a, 5, 400_000, caption="Comanda la 3 noaptea #adorpeWolt")
    paid(conn, b, 4, 300_000, caption="Mancare rapida")
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    source = summary_source(conn, draft)
    assert "Comanda la 3 noaptea #adorpeWolt" in source
    assert "Ana" in source and "Bogdan" in source
    assert source.index("Ana") < source.index("Bogdan")
    assert "400000" not in source and "400,000" not in source


SOURCE = "Ana · tiktok · 2026-12-07\nLivrare in 20 de minute #adorpeWolt"


def test_summary_rejects_numbers_not_in_posts(conn: sqlite3.Connection) -> None:
    fake = FakeClient(
        [
            '{"angle": "Delivery in 15 minutes", "key_messages": []}',
            '{"angle": "Fast delivery", "key_messages": ["#adorpeWolt"]}',
        ]
    )
    summary = summarize_campaign(SOURCE, "Wolt", fake)
    assert summary.angle == "Fast delivery"
    assert summary.key_messages == ["#adorpeWolt"]
    assert len(fake.calls) == 2


def test_summary_keeps_numbers_from_posts(conn: sqlite3.Connection) -> None:
    fake = FakeClient(['{"angle": "Food in 20 minutes", "key_messages": []}'])
    assert summarize_campaign(SOURCE, "Wolt", fake).angle == "Food in 20 minutes"
    assert len(fake.calls) == 1


def test_summary_twice_invalid_leaves_angle_empty(conn: sqlite3.Connection) -> None:
    bad = '{"angle": "Reached 2 million people", "key_messages": []}'
    summary = summarize_campaign(SOURCE, "Wolt", FakeClient([bad, bad]))
    assert summary == CampaignSummary(angle="", key_messages=[])


def test_summary_allows_at_most_three_key_messages(conn: sqlite3.Connection) -> None:
    four = '{"angle": "Fast", "key_messages": ["a", "b", "c", "d"]}'
    three = '{"angle": "Fast", "key_messages": ["a", "b", "c"]}'
    assert summarize_campaign(SOURCE, "Wolt", FakeClient([four, three])).key_messages == [
        "a",
        "b",
        "c",
    ]
