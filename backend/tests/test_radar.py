import sqlite3
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from app.config import SCORE_PART_KEYS, PricingConfig, load_pricing
from app.graphs import radar as radar_graph
from app.graphs.radar import (
    Cluster,
    PaidPost,
    _spend,  # pyright: ignore[reportPrivateUsage]
    cluster_campaigns,
    creator_spend,
    describe_campaign,
    load_paid_posts,
    opportunity_score,
    score_opportunities,
    score_parts,
    summarize_campaign,
    summary_source,
)
from app.models.schemas import (
    BudgetTier,
    CampaignCreator,
    CampaignSummary,
    Organization,
    ScorePart,
    SponsorCreate,
)
from app.services import cache
from app.services.brand_contacts import import_contacts
from app.services.creator_pricing import BrandPricing, price_creator
from app.services.creators import CreatorTerms
from app.services.orgs import add_sponsor, create_org, list_sponsors
from app.services.pricing import creator_price, offer_total, premium_price
from app.services.radar import CampaignDraft, OpportunityDraft
from tests.test_inbound import (
    _creator,  # pyright: ignore[reportPrivateUsage]
    add_exposure,
    add_post,
    make_premium,
)
from tests.test_llm import FakeClient

TODAY = date(2026, 12, 12)
CFG = load_pricing()
# The pre-#114 minimum, for tests about the gap, the window and brands, not the minimum.
CFG_TWO = CFG.model_copy(update={"campaign_min_creators": 2})
_items = 0


def post(
    creator_id: int,
    day_offset: int,
    brand: str = "Wolt",
    views: int = 1000,
    item: int | None = None,
    is_roster: bool = False,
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
        is_roster=is_roster,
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
    assert len(cluster_campaigns([post(1, -30), post(2, -9)], TODAY, CFG_TWO)) == 1
    assert cluster_campaigns([post(1, -31), post(2, -9)], TODAY, CFG_TWO) == []


def test_config_minimum_is_one() -> None:
    assert load_pricing().campaign_min_creators == 1


def test_single_outside_creator_is_a_campaign() -> None:
    clusters = cluster_campaigns([post(1, -2)], TODAY, CFG)
    assert len(clusters) == 1
    assert clusters[0].creator_ids == frozenset({1})


def test_single_creator_is_not_a_campaign_when_the_minimum_is_two() -> None:
    assert cluster_campaigns([post(1, -10), post(1, -8), post(1, -3)], TODAY, CFG_TWO) == []


def test_roster_only_cluster_is_dropped() -> None:
    posts = [post(1, -5, is_roster=True), post(2, -3, is_roster=True)]
    assert cluster_campaigns(posts, TODAY, CFG) == []


def test_mixed_cluster_is_a_campaign() -> None:
    posts = [post(1, -5, is_roster=True), post(2, -2)]
    clusters = cluster_campaigns(posts, TODAY, CFG)
    assert len(clusters) == 1
    assert clusters[0].creator_ids == frozenset({1, 2})


def test_posts_older_than_window_are_ignored() -> None:
    posts = [post(1, -91), post(2, -80)]
    assert cluster_campaigns(posts, TODAY, CFG_TWO) == []
    wide = CFG_TWO.model_copy(update={"campaign_window_days": 180})
    assert len(cluster_campaigns(posts, TODAY, wide)) == 1


def test_gap_and_minimum_come_from_config() -> None:
    posts = [post(1, -10), post(2, -3)]
    assert (
        cluster_campaigns(posts, TODAY, CFG_TWO.model_copy(update={"campaign_gap_days": 5})) == []
    )
    three = CFG.model_copy(update={"campaign_min_creators": 3})
    assert cluster_campaigns(posts, TODAY, three) == []


def test_brands_cluster_separately() -> None:
    posts = [post(1, -10), post(2, -3, brand="Glovo"), post(3, -4, brand="Glovo")]
    clusters = cluster_campaigns(posts, TODAY, CFG_TWO)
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
    assert all(p.views is None for p in posts)  # unknown stays unknown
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
    """A watchlist (outside) creator: a campaign needs at least one (#114)."""
    creator_id = _creator(conn, org.id, name)
    conn.execute(
        "UPDATE creators SET median_views_10 = ?, is_roster = 0 WHERE id = ?", (median, creator_id)
    )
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


def test_spend_falls_back_to_post_median_and_unknown_views_are_left_out(
    conn: sqlite3.Connection, org: Organization
) -> None:
    assert creator_spend(None, None, [10_000, 0], CFG) == creator_price(5_000, 8)
    assert creator_spend(None, None, [], CFG) is None  # unknown, never 0
    c = creator(conn, org, "Cezar", None)
    d = creator(conn, org, "Dana", 50_000)
    paid(conn, c, 9, 10_000)
    paid(conn, c, 5, None)
    paid(conn, d, 4, None)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert draft.total_views == 10_000
    assert draft.est_spend_eur == offer_total([creator_price(10_000, 8), creator_price(50_000, 10)])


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


def draft(
    brand: str = "Wolt",
    views: int | None = 1_000_000,
    last_days_ago: int = 3,
    category: str = "food_delivery",
    post_count: int = 2,
) -> CampaignDraft:
    last = TODAY - timedelta(days=last_days_ago)
    return CampaignDraft(
        brand=brand,
        category=category,
        creators=[
            CampaignCreator(creator_id=1, name="Ana", is_roster=False, views=views),
            CampaignCreator(creator_id=2, name="Bogdan", is_roster=False, views=0),
        ],
        first_seen=last - timedelta(days=7),
        last_seen=last,
        total_views=views,
        est_spend_eur=2600.0,
        exposure_ids=[1, 2],
        post_count=post_count,
    )


def wolt_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Wolt",
            category="food_delivery",
            competitors=["Glovo", "Bolt Food", "Uber Eats", "glovo"],
        ),
    )
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Glovo", category="food_delivery", budget_tier="high")
    )
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Bolt Food", category="quick_service_restaurants", budget_tier="low"),
    )


def rivals(opps: list[OpportunityDraft]) -> list[OpportunityDraft]:
    """Only the competitor opportunities: each campaign also has a `same_brand` one (#114)."""
    return [o for o in opps if o.kind == "competitor"]


def parts(
    *,
    posts: int = 1,
    creators: int = 1,
    views: int | None = None,
    estimated: bool = False,
    days: int = 0,
    tier: BudgetTier = "mid",
    contact: bool = False,
    cfg: PricingConfig = CFG,
) -> list[ScorePart]:
    return score_parts(
        post_count=posts,
        creator_count=creators,
        total_views=views,
        views_estimated=estimated,
        days_since_last_post=days,
        budget_tier=tier,
        has_contact=contact,
        cfg=cfg,
    )


def part(found: list[ScorePart], key: str) -> ScorePart:
    return next(p for p in found if p.key == key)


def test_score_one_post_unknown_views() -> None:  # #158
    # recency 0.25 + posts 0.2 × 1/5 + creators 0.15 × 1/3 + tier 0.15 × 0.75 = 0.4525
    found = parts()
    assert [p.key for p in found] == list(SCORE_PART_KEYS)
    assert opportunity_score(found, CFG) == 0.4525
    views = part(found, "views")
    assert (views.points, views.estimated) == (0.0, False)


def test_score_full_marks() -> None:  # #158
    found = parts(posts=5, creators=3, views=500_000, tier="high", contact=True)
    assert opportunity_score(found, CFG) == 1.0


def test_score_parts_values() -> None:  # #158
    assert part(parts(views=50_000), "views").value == 0.8245
    assert part(parts(posts=10), "paid_posts").value == 1.0
    assert part(parts(days=14), "recency").value == 0.3679
    assert part(parts(days=-2), "recency").value == 1.0  # a post dated after today


def test_score_weights_come_from_config() -> None:  # #158
    weights = dict.fromkeys(SCORE_PART_KEYS, 0.0) | {"recency": 0.9999, "paid_posts": 0.0001}
    score_cfg = CFG.opportunity_score.model_copy(update={"weights": weights})
    cfg = CFG.model_copy(update={"opportunity_score": score_cfg})
    assert opportunity_score(parts(cfg=cfg), cfg) == 0.9999


def test_estimated_views_part_is_marked() -> None:  # #158
    assert part(parts(views=10_000, estimated=True), "views").estimated


def test_contact_part_counts_a_usable_contact(
    conn: sqlite3.Connection, org: Organization
) -> None:  # #158
    wolt_catalog(conn, org)
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Glovo",
                "handles": ["glovoro"],
                "value": "presa@glovo.ro",
                "kind": "generic",
                "sourceUrl": "https://glovo.ro/presa",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    opps = {o.brand: o for o in score_opportunities(conn, org.id, [draft()], [], TODAY, CFG)}
    assert part(opps["Glovo"].score_parts, "contact").value == 1.0
    assert part(opps["Bolt Food"].score_parts, "contact").value == 0.0


def test_campaign_with_unknown_views_scores_above_zero(
    conn: sqlite3.Connection, org: Organization
) -> None:  # #158 AC2
    wolt_catalog(conn, org)
    opps = score_opportunities(conn, org.id, [draft(views=None, post_count=1)], [], TODAY, CFG)
    assert opps and all(o.score > 0 for o in opps)


def test_one_opportunity_per_competitor(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    opps = rivals(score_opportunities(conn, org.id, [draft()], [], TODAY, CFG))
    by_brand = {o.brand: o for o in opps}
    assert sorted(by_brand) == ["Bolt Food", "Glovo", "Uber Eats"]
    assert (by_brand["Glovo"].category, by_brand["Glovo"].budget_tier) == ("food_delivery", "high")
    assert (by_brand["Bolt Food"].category, by_brand["Bolt Food"].budget_tier) == (
        "quick_service_restaurants",
        "low",
    )
    assert (by_brand["Uber Eats"].category, by_brand["Uber Eats"].budget_tier) == (
        "food_delivery",
        "mid",
    )
    assert all(o.campaign_index == 0 and o.est_budget_eur == 2600.0 for o in opps)


def test_competitor_with_recent_paid_post_is_active(
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt_catalog(conn, org)
    paid_posts = [post(5, -12, brand="glovo"), post(6, -31, brand="Bolt Food")]
    opps = rivals(score_opportunities(conn, org.id, [draft()], paid_posts, TODAY, CFG))
    active = {o.brand: o.is_active for o in opps}
    assert active == {"Glovo": True, "Bolt Food": False, "Uber Eats": False}


def test_partner_campaign_brand_is_flagged(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="eMAG", category="ecommerce", competitors=["Altex"], is_ecosystem_partner=True
        ),
    )
    opps = rivals(
        score_opportunities(
            conn, org.id, [draft(), draft("eMAG", category="ecommerce")], [], TODAY, CFG
        )
    )
    assert {o.brand: o.campaign_brand_is_partner for o in opps} == {
        "Glovo": False,
        "Bolt Food": False,
        "Uber Eats": False,
        "Altex": True,
    }


def test_opportunities_sorted_by_score(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    add_sponsor(
        conn, org.id, SponsorCreate(brand="eMAG", category="ecommerce", competitors=["Altex"])
    )
    drafts = [draft("eMAG", views=5_000, category="ecommerce"), draft(views=2_000_000)]
    opps = score_opportunities(conn, org.id, drafts, [], TODAY, CFG)
    assert [o.campaign_index for o in opps][:3] == [1, 1, 1]
    scores = [o.score for o in opps]
    assert scores == sorted(scores, reverse=True)
    glovo = next(o for o in opps if o.brand == "Glovo")
    assert len(glovo.score_parts) == 6
    assert glovo.score == opportunity_score(glovo.score_parts, CFG)


def test_why_now_has_code_numbers(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    paid_posts = [post(5, -12, brand="Glovo")]
    opps = score_opportunities(conn, org.id, [draft()], paid_posts, TODAY, CFG)
    by_brand = {o.brand: o.why_now for o in opps}
    assert by_brand["Glovo"] == (
        "Wolt ran paid posts with 2 creators from 2026-12-02 to 2026-12-09;"
        " Glovo is also running paid posts"
    )
    assert by_brand["Bolt Food"] == (
        "Wolt ran paid posts with 2 creators from 2026-12-02 to 2026-12-09;"
        " Bolt Food has no paid post in the last 30 days"
    )


def test_summary_allows_numbers_from_the_brand_line(conn: sqlite3.Connection) -> None:
    fake = FakeClient(['{"angle": "7-Eleven is open all night", "key_messages": []}'])
    summary = summarize_campaign("Ana · tiktok · 2026-12-07\nCafea #7eleven", "7-Eleven", fake)
    assert summary.angle == "7-Eleven is open all night"
    assert len(fake.calls) == 1


def test_failed_summary_is_cached_and_replayed_in_demo_mode(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = '{"angle": "Reached 2 million people", "key_messages": []}'
    first = FakeClient([bad, bad])
    assert summarize_campaign(SOURCE, "Wolt", first) == CampaignSummary(angle="", key_messages=[])
    assert len(first.calls) == 2
    monkeypatch.setenv("DEMO_MODE", "1")
    second = FakeClient([])
    assert summarize_campaign(SOURCE, "Wolt", second) == CampaignSummary(angle="", key_messages=[])
    assert second.calls == []


def test_failed_summary_of_another_prompt_is_not_replayed(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = '{"angle": "Reached 2 million people", "key_messages": []}'
    summarize_campaign(SOURCE, "Wolt", FakeClient([bad, bad]))  # caches the empty fallback

    def fixed_prompt(name: str) -> str:
        return f"{name}: a fixed prompt"

    monkeypatch.setattr(radar_graph, "load_prompt", fixed_prompt)
    fixed = FakeClient(['{"angle": "Food in 20 minutes", "key_messages": []}'])
    assert summarize_campaign(SOURCE, "Wolt", fixed).angle == "Food in 20 minutes"
    assert len(fixed.calls) == 1  # asked again: the other prompt's fallback is not its own


def test_failed_summary_cached_before_the_prompt_was_keyed_still_replays_in_demo_mode(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = f"Brand: Wolt\n\n{SOURCE}"
    cache.cached(
        "llm_fallback",
        {"model": "fake", "prompt": "campaign_summary", "user": shown},
        lambda: {"angle": "", "key_messages": []},
    )
    fake = FakeClient([])
    monkeypatch.setenv("DEMO_MODE", "1")
    assert summarize_campaign(SOURCE, "Wolt", fake) == CampaignSummary(angle="", key_messages=[])
    assert fake.calls == []


def test_competitor_variants_list_one_opportunity(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Wolt",
            category="food_delivery",
            name_variants=["Wolt Romania"],
            competitors=["Bolt Food", "Bolt", "Wolt Romania"],
        ),
    )
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Bolt Food", category="food_delivery", name_variants=["Bolt"]),
    )
    opps = rivals(score_opportunities(conn, org.id, [draft()], [], TODAY, CFG))
    assert [o.brand for o in opps] == ["Bolt Food"]


def test_paid_row_without_content_item_makes_competitor_active(
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt_catalog(conn, org)
    glovo_creator = creator(conn, org, "Gina", 1000)
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, confidence, posted_at) VALUES (?, NULL, 'Glovo', 'food_delivery',"
        " 'paid_ad', 0.9, ?)",
        (glovo_creator, datetime(2026, 12, 2, 12).isoformat()),
    )
    conn.commit()
    opps = score_opportunities(conn, org.id, [draft()], [], TODAY, CFG)
    assert {o.brand: o.is_active for o in opps}["Glovo"] is True


def test_premium_creator_spend_is_the_offer_price(
    conn: sqlite3.Connection, org: Organization
) -> None:
    make_premium(conn, premium := creator(conn, org, "Inna", 50_000), 15000)
    other = creator(conn, org, "Ana", 200_000)
    paid(conn, premium, 10, 400_000)
    paid(conn, other, 6, 300_000)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    # Wolt is a food_delivery brand: category factor 1.0 (default), no partner factor
    assert draft.est_spend_eur == offer_total(
        [premium_price(15000, "food_delivery", False, CFG), creator_price(200_000, 10)]
    )
    assert draft.est_spend_eur == 17000.0


def test_load_paid_posts_carries_is_roster(conn: sqlite3.Connection, org: Organization) -> None:
    ours = creator(conn, org, "Ours", 1000)
    theirs = creator(conn, org, "Theirs", 1000)
    conn.execute("UPDATE creators SET is_roster = 1 WHERE id = ?", (ours,))
    conn.commit()
    paid(conn, ours, 3, 100)
    paid(conn, theirs, 2, 100)
    by_creator = {p.creator_id: p.is_roster for p in load_paid_posts(conn, org.id)}
    assert by_creator == {ours: True, theirs: False}


def test_why_now_says_one_creator(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    one = draft()
    one.creators = one.creators[:1]
    opps = score_opportunities(conn, org.id, [one], [], TODAY, CFG)
    text = next(o.why_now for o in opps if o.brand == "Glovo")
    assert "with 1 creator " in text
    assert "1 creators" not in text


# --- "Pitch this brand" (#114) -------------------------------------------------------------


def test_each_campaign_has_one_same_brand_opportunity(
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt_catalog(conn, org)
    opps = score_opportunities(conn, org.id, [draft()], [], TODAY, CFG)
    same = [o for o in opps if o.kind == "same_brand"]
    assert len(same) == 1
    assert (same[0].brand, same[0].is_active, same[0].category) == ("Wolt", True, "food_delivery")
    assert sorted(o.brand for o in opps if o.kind == "competitor") == [
        "Bolt Food",
        "Glovo",
        "Uber Eats",
    ]


def test_brand_outside_catalog_gets_only_same_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt_catalog(conn, org)
    [only] = score_opportunities(
        conn, org.id, [draft("lidlromania", category="uncategorized")], [], TODAY, CFG
    )
    assert (only.kind, only.brand, only.budget_tier, only.category) == (
        "same_brand",
        "lidlromania",
        "mid",
        "uncategorized",
    )


def test_same_brand_score_uses_the_campaign(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Wolt", category="food_delivery", budget_tier="high")
    )
    drafts = [draft(views=500_000), draft("Notino", views=2_000_000, category="beauty")]
    opps = score_opportunities(conn, org.id, drafts, [], TODAY, CFG)
    wolt = next(o for o in opps if o.kind == "same_brand" and o.brand == "Wolt")
    assert wolt.score == opportunity_score(
        parts(posts=2, creators=2, views=500_000, days=3, tier="high"), CFG
    )
    assert wolt.est_budget_eur == 2600.0


def test_same_brand_why_now(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    opps = score_opportunities(conn, org.id, [draft()], [], TODAY, CFG)
    same = next(o for o in opps if o.kind == "same_brand")
    assert same.why_now == (
        "Wolt paid Ana, Bogdan for paid posts from 2026-12-02 to 2026-12-09;"
        " offer them our roster next."
    )


def test_same_brand_of_partner_has_no_partner_flag(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="eMAG", category="ecommerce", competitors=["Altex"], is_ecosystem_partner=True
        ),
    )
    opps = score_opportunities(conn, org.id, [draft("eMAG", category="ecommerce")], [], TODAY, CFG)
    flags = {o.kind: o.campaign_brand_is_partner for o in opps}
    assert flags == {"same_brand": False, "competitor": True}


def test_rescan_keeps_same_brand_id(conn: sqlite3.Connection, org: Organization) -> None:
    from app.services.radar import list_opportunities, save_scan

    wolt_catalog(conn, org)
    drafts = [draft()]
    save_scan(conn, org.id, drafts, score_opportunities(conn, org.id, drafts, [], TODAY, CFG))
    first = {o.kind: o.id for o in list_opportunities(conn, org.id) if o.kind == "same_brand"}
    save_scan(conn, org.id, drafts, score_opportunities(conn, org.id, drafts, [], TODAY, CFG))
    second = {o.kind: o.id for o in list_opportunities(conn, org.id) if o.kind == "same_brand"}
    assert first == second and len(first) == 1


# --- Instagram reach estimate (#114) ----------------------------------------------------


def instagram_paid(
    conn: sqlite3.Connection, creator_id: int, days_ago: int, views: int | None, story: bool
) -> int:
    exposure = paid(conn, creator_id, days_ago, views)
    conn.execute(
        "UPDATE content_items SET platform = 'instagram', is_story = ? WHERE id ="
        " (SELECT content_item_id FROM brand_exposures WHERE id = ?)",
        (int(story), exposure),
    )
    conn.commit()
    return exposure


def test_instagram_post_without_views_uses_follower_estimate(
    conn: sqlite3.Connection, org: Organization
) -> None:
    gina = creator(conn, org, "Gina", None)
    conn.execute("UPDATE creators SET instagram_followers = 1000000 WHERE id = ?", (gina,))
    conn.commit()
    instagram_paid(conn, gina, 3, None, story=False)
    instagram_paid(conn, gina, 2, None, story=True)
    [p1, p2] = sorted(load_paid_posts(conn, org.id), key=lambda p: p.day)
    assert (p1.views, p1.views_estimated) == (100_000, True)
    assert (p2.views, p2.views_estimated) == (50_000, True)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert draft.total_views == 150_000 and draft.views_estimated
    assert draft.est_spend_eur is not None and draft.est_spend_eur > 0


def test_real_views_and_unknown_followers_are_not_estimated(
    conn: sqlite3.Connection, org: Organization
) -> None:
    gina = creator(conn, org, "Gina", None)
    conn.execute("UPDATE creators SET instagram_followers = 1000000 WHERE id = ?", (gina,))
    ana = creator(conn, org, "Ana", None)
    conn.commit()
    instagram_paid(conn, gina, 3, 42_000, story=False)
    instagram_paid(conn, ana, 2, None, story=False)
    by_creator = {p.creator_id: p for p in load_paid_posts(conn, org.id)}
    assert (by_creator[gina].views, by_creator[gina].views_estimated) == (42_000, False)
    assert (by_creator[ana].views, by_creator[ana].views_estimated) == (None, False)
    assert not describe_campaign(conn, org.id, only_cluster(conn, org), CFG).views_estimated


def test_instagram_campaign_with_no_views_gets_the_floor(
    conn: sqlite3.Connection, org: Organization
) -> None:  # review I3, #158
    wolt_catalog(conn, org)
    gina = creator(conn, org, "Gina", None)  # no follower count: nothing to estimate from
    ana = creator(conn, org, "Ana", None)
    instagram_paid(conn, gina, 3, None, story=False)
    instagram_paid(conn, ana, 2, None, story=True)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert (draft.total_views, draft.views_estimated) == (None, False)
    assert (draft.est_spend_eur, draft.spend_is_floor) == (2500.0, True)  # Wolt: tier mid
    assert [c.views for c in draft.creators] == [None, None]
    opps = score_opportunities(conn, org.id, [draft], [], TODAY, CFG)
    assert {o.kind: o.est_budget_eur for o in opps}["same_brand"] == 2500.0
    from app.services.radar import list_campaigns, list_opportunities, save_scan

    save_scan(conn, org.id, [draft], opps)
    [saved] = list_campaigns(conn, org.id, "http://test/")
    assert (saved.total_views, saved.est_spend_eur) == (None, 2500.0)
    assert all(o.est_budget_eur == 2500.0 for o in list_opportunities(conn, org.id))


def test_floor_uses_the_brand_tier(conn: sqlite3.Connection, org: Organization) -> None:  # #158
    wolt_catalog(conn, org)  # Glovo: tier high
    gina = creator(conn, org, "Gina", None)
    paid(conn, gina, 3, None, brand="Glovo")
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert (draft.est_spend_eur, draft.spend_is_floor) == (5000.0, True)


def test_floor_outside_the_catalog_is_mid(conn: sqlite3.Connection, org: Organization) -> None:
    gina = creator(conn, org, "Gina", None)  # #158
    paid(conn, gina, 3, None, brand="Notino", category="beauty")
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert (draft.est_spend_eur, draft.spend_is_floor) == (2500.0, True)


def test_one_known_price_means_no_floor(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)  # #158
    ana = creator(conn, org, "Ana", 200_000)
    gina = creator(conn, org, "Gina", None)
    paid(conn, ana, 3, 200_000)
    paid(conn, gina, 2, None)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    assert draft.spend_is_floor is False
    assert draft.est_spend_eur is not None and draft.est_spend_eur not in (2500.0, 0.0)


def test_a_fixed_fee_creator_keeps_a_price_without_views(
    conn: sqlite3.Connection, org: Organization
) -> None:  # review I3
    from app.services.creators import CreatorTerms

    assert creator_spend(None, None, [], CFG, CreatorTerms(15000.0, (), {})) == 15000.0


def test_same_brand_why_now_on_one_day(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    one_day = replace(draft(), first_seen=TODAY, last_seen=TODAY)
    opps = score_opportunities(conn, org.id, [one_day], [], TODAY, CFG)
    same = next(o for o in opps if o.kind == "same_brand")
    assert (
        same.why_now
        == "Wolt paid Ana, Bogdan for paid posts on 2026-12-12; offer them our roster next."
    )
    rival = next(o for o in opps if o.kind == "competitor")
    assert "ran paid posts with 2 creators on 2026-12-12;" in rival.why_now


def test_radar_spend_uses_the_creators_own_rule(
    conn: sqlite3.Connection, org: Organization
) -> None:
    inna = creator(conn, org, "Inna", 50_000)
    make_premium(conn, inna, 15000)
    ana = creator(conn, org, "Ana", 200_000)
    conn.execute(
        "UPDATE creators SET category_factors_json = ? WHERE id = ?",
        ('{"food_delivery": 2.0}', inna),
    )
    conn.execute(
        "UPDATE creators SET category_factors_json = ? WHERE id = ?",
        ('{"food_delivery": 1.5}', ana),
    )
    conn.commit()
    paid(conn, inna, 10, 400_000)
    paid(conn, ana, 6, 300_000)
    draft = describe_campaign(conn, org.id, only_cluster(conn, org), CFG)
    brand = BrandPricing("food_delivery", False)
    inna_price = price_creator(50_000, None, CreatorTerms(15000.0, (), {"food_delivery": 2.0}),
                               brand, CFG).price_eur  # fmt: skip
    ana_price = price_creator(200_000, None, CreatorTerms(None, (), {"food_delivery": 1.5}),
                              brand, CFG).price_eur  # fmt: skip
    assert (inna_price, ana_price) == (30000.0, 3000.0)
    assert draft.est_spend_eur == offer_total([inna_price, ana_price]) == 33000.0


def test_competitors_that_are_market_brands_still_expand(  # #182 AC 5
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt_catalog(conn, org)  # added without by_user: every brand is a market brand
    assert not any(s.is_roster_sponsor for s in list_sponsors(conn, org.id))
    opps = rivals(score_opportunities(conn, org.id, [draft()], [], TODAY, CFG))
    assert sorted(o.brand for o in opps) == ["Bolt Food", "Glovo", "Uber Eats"]


def test_counter_brief_never_words_a_floor_as_measured_spend() -> None:  # review I3 (#186)
    assert _spend(None) == "unknown"
    assert _spend(2500.0) == "est. €2,500.00"
    floor = _spend(2500.0, True)
    assert floor == "at least €2,500.00 (budget-tier floor estimate)"
    assert "est." not in floor


def test_unknown_views_part_is_marked_unknown() -> None:  # review S4 (#186)
    views = part(parts(), "views")
    assert (views.points, views.unknown) == (0.0, True)
    assert not part(parts(views=10_000), "views").unknown
    assert not part(parts(views=10_000), "paid_posts").unknown
