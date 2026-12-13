import asyncio
import json
import re
import sqlite3
from contextlib import closing

import pytest

from app.config import load_category_audience
from app.graphs.radar import BUILD_LOCKS, build_counter_brief, run_counter_campaign, run_scan
from app.models.db import connect
from app.models.schemas import (
    Audience,
    Offer,
    Opportunity,
    Organization,
    RunEvent,
    SponsorCreate,
)
from app.services.audience import combined_target, store_estimate
from app.services.cache import JsonValue
from app.services.offers import get_offer, save_offer, shared_offer
from app.services.orgs import add_sponsor, create_org
from app.services.pricing import build_budget
from app.services.radar import list_campaigns, list_opportunities
from tests.test_inbound import Unreachable
from tests.test_inbound_graph import priced_creator
from tests.test_llm import FakeClient
from tests.test_radar import TODAY, paid
from tests.test_radar_graph import ANSWER, seed_wolt_campaign

MEDIA = "http://test/"


def creator_id(conn: sqlite3.Connection, org: Organization, name: str) -> int:
    row = conn.execute(
        "SELECT id FROM creators WHERE org_id = ? AND name = ?", (org.id, name)
    ).fetchone()
    return row["id"]


def scan(org: Organization, answer: str = ANSWER) -> None:
    run_scan(org.id, TODAY, FakeClient([answer]))


def glovo(conn: sqlite3.Connection, org: Organization) -> Opportunity:
    [found] = [o for o in list_opportunities(conn, org.id) if o.brand == "Glovo"]
    return found


@pytest.fixture
def wolt(conn: sqlite3.Connection, org: Organization) -> Opportunity:
    """The Wolt campaign (Ana, Bogdan) scanned; the Glovo opportunity."""
    seed_wolt_campaign(conn, org)
    scan(org)
    return glovo(conn, org)


def test_brief_is_for_the_competitor(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    brief = counter.request.brief
    assert (brief.brand, brief.category) == ("Glovo", "food_delivery")
    assert brief.budget_eur == build_budget(campaign.est_spend_eur, wolt.budget_tier)
    assert (counter.campaign_id, counter.rival) == (campaign.id, "Wolt")
    assert counter.est_spend_eur == campaign.est_spend_eur
    assert brief.mandatory_messages == brief.exclusions == []
    assert brief.timeline is None and brief.max_under18_share is None


def test_brief_target_is_the_rivals_combined_audience(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    young = Audience(
        source="estimated",
        age_band_shares={"13-17": 0.1, "18-24": 0.6, "25-34": 0.2, "35+": 0.1},
        country_shares={"RO": 0.9, "OTHER": 0.1},
        language_mix={},
    )
    older = Audience(
        source="estimated",
        age_band_shares={"13-17": 0.0, "18-24": 0.1, "25-34": 0.3, "35+": 0.6},
        country_shares={"MD": 0.7, "RO": 0.3},
        language_mix={},
    )
    store_estimate(conn, creator_id(conn, org, "Ana"), young)
    store_estimate(conn, creator_id(conn, org, "Bogdan"), older)
    scan(org)
    brief = build_counter_brief(conn, org.id, glovo(conn, org).id, MEDIA).request.brief
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    views = {c.name: c.views or 0 for c in campaign.creators}
    bands, countries = combined_target([(young, views["Ana"]), (older, views["Bogdan"])])
    assert (brief.target_age_bands, brief.target_countries) == (bands, countries)
    assert bands and countries


def test_brief_without_audience_data_uses_the_category_default(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    default = load_category_audience().by_category["food_delivery"]
    for opportunity in (wolt, same_brand(conn, org)):
        counter = build_counter_brief(conn, org.id, opportunity.id, MEDIA)
        brief = counter.request.brief
        assert brief.target_age_bands == default.age_bands
        assert brief.target_countries == default.countries
        assert counter.target_source == "the food delivery default"


def test_brief_of_a_brand_without_category_uses_the_general_default(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET category = 'uncategorized' WHERE org_id = ?", (org.id,))
    conn.commit()
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    default = load_category_audience().default
    assert counter.request.brief.target_age_bands == default.age_bands
    assert counter.request.brief.target_countries == default.countries
    assert counter.target_source == "the general default"


def test_brief_takes_only_the_missing_part_from_the_default(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    abroad = Audience(
        source="estimated",
        age_band_shares={"18-24": 0.7, "25-34": 0.3},
        country_shares={"OTHER": 1.0},  # no country above the threshold
        language_mix={},
    )
    store_estimate(conn, creator_id(conn, org, "Ana"), abroad)
    scan(org)
    counter = build_counter_brief(conn, org.id, glovo(conn, org).id, MEDIA)
    brief = counter.request.brief
    assert brief.target_age_bands == ["18-24", "25-34"]
    assert brief.target_countries == load_category_audience().by_category["food_delivery"].countries
    assert counter.target_source == "1 creator's audience and the food delivery default"


def test_brief_budget_has_the_tier_floor(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET est_spend_eur = 300 WHERE org_id = ?", (org.id,))
    conn.commit()
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)  # Glovo: high tier
    assert counter.request.brief.budget_eur == 5000
    assert counter.budget_is_floor
    conn.execute("UPDATE campaigns SET est_spend_eur = 7000 WHERE org_id = ?", (org.id,))
    conn.commit()
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    assert counter.request.brief.budget_eur == 10000
    assert not counter.budget_is_floor


def test_brief_objectives_carry_the_rival_angle(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    # the objectives are what people read and the client link shows: no match-only line in them
    assert counter.request.brief.objectives == [
        "Reach the audience Wolt reached with 2 creators",
        "Differentiate from Wolt's angle: Late-night food",
    ]
    assert counter.match_context == ("Glovo is a food delivery brand",)


def test_empty_angle_gives_no_differentiate_line(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET angle_summary = '  ' WHERE org_id = ?", (org.id,))
    conn.commit()
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    assert counter.request.brief.objectives == ["Reach the audience Wolt reached with 2 creators"]
    assert counter.match_context == ("Glovo is a food delivery brand",)


def test_brief_objectives_name_the_adjacent_categories(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute(
        "UPDATE sponsor_catalog SET adjacent_categories_json = ? WHERE org_id = ? AND brand = ?",
        ('["grocery_retail", "snacks"]', org.id, "Glovo"),
    )
    conn.commit()
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    assert counter.match_context[-1] == "Glovo also fits grocery retail, snacks"
    assert "#adorpeWolt" not in " ".join(counter.match_context)  # never the rival's messages
    assert "Glovo also fits" not in " ".join(counter.request.brief.objectives)


def test_chips_are_catalog_competitors_plus_rival(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    assert build_counter_brief(conn, org.id, wolt.id, MEDIA).request.competitors == ["Wolt"]
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Wolt",
            category="food_delivery",
            competitors=["Glovo", "Bolt Food"],
            name_variants=["Wolt SRL"],
        ),
    )
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Glovo",
            category="food_delivery",
            budget_tier="high",
            competitors=["Wolt SRL", "Tazz", "tazz"],
        ),
    )
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    assert counter.request.competitors == ["Wolt SRL", "Tazz"]


def test_every_rival_creator_is_blocked_with_evidence(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    ana, bogdan = creator_id(conn, org, "Ana"), creator_id(conn, org, "Bogdan")
    newest_ana = paid(conn, ana, 6, 100_000, caption="Din nou #adorpeWolt")
    conn.execute("UPDATE creators SET is_roster = 0 WHERE id = ?", (bogdan,))
    conn.commit()
    scan(org)
    counter = build_counter_brief(conn, org.id, glovo(conn, org).id, MEDIA)
    assert set(counter.blocked) == {ana, bogdan}
    assert all(f.severity == "hard_block" for f in counter.blocked.values())
    ana_finding = counter.blocked[ana]
    assert ana_finding.exposure is not None and ana_finding.exposure.id == newest_ana
    bogdan_exposure = counter.blocked[bogdan].exposure
    assert bogdan_exposure is not None and bogdan_exposure.creator_id == bogdan
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    assert ana_finding.reason == (
        f"Ran Wolt's paid campaign {campaign.first_seen} – {campaign.last_seen}:"
        " blocked for this counter-campaign"
    )


def test_unknown_or_foreign_opportunity_raises(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    other = create_org(conn, "Other Org")
    with pytest.raises(LookupError):
        build_counter_brief(conn, org.id, wolt.id + 999, MEDIA)
    with pytest.raises(LookupError):
        build_counter_brief(conn, other.id, wolt.id, MEDIA)


def test_hidden_campaign_raises(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET is_current = 0 WHERE org_id = ?", (org.id,))
    conn.commit()
    with pytest.raises(LookupError):
        build_counter_brief(conn, org.id, wolt.id, MEDIA)


def collect_build(org: Organization, opportunity_id: int) -> list[RunEvent]:
    async def run() -> list[RunEvent]:
        async def one() -> list[RunEvent]:
            return [
                e
                async for e in run_counter_campaign(
                    org.id, opportunity_id, TODAY, MEDIA, Unreachable()
                )
            ]

        first, second = await asyncio.gather(one(), one())
        return [*first, *second]

    return asyncio.run(run())


def test_a_double_build_saves_one_offer(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    events = collect_build(org, wolt.id)
    ids = {e.result_id for e in events if e.result_id is not None}
    assert len(ids) == 1
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 1
    assert sum(e.step == "save_offer" and e.status == "done" for e in events) == 2
    assert not BUILD_LOCKS


def test_save_fails_cleanly_when_a_scan_replaced_the_campaign(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    collect_build(org, wolt.id)
    offer_id = conn.execute("SELECT id FROM offers").fetchone()["id"]
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None and offer.source_campaign_id == wolt.campaign_id
    conn.execute("DELETE FROM offers")
    conn.execute("DELETE FROM opportunities")
    conn.execute("DELETE FROM campaigns")
    # A later scan reuses the freed id for another brand's campaign.
    conn.execute(
        "INSERT INTO campaigns (id, org_id, brand, is_current) VALUES (?, ?, 'Bolt', 1)",
        (wolt.campaign_id, org.id),
    )
    conn.execute(
        "INSERT INTO opportunities (org_id, campaign_id, brand, category, is_active, score,"
        " why_now, est_budget_eur)"
        " VALUES (?, ?, 'Uber', 'food_delivery', 1, 1.0, 'x', 1.0)",
        (org.id, wolt.campaign_id),
    )
    conn.commit()
    with pytest.raises(LookupError, match="scan replaced it"):
        save_offer(conn, org.id, offer)
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0
    assert not conn.in_transaction


# --- "Pitch this brand" (#114) -------------------------------------------------------------


def same_brand(conn: sqlite3.Connection, org: Organization) -> Opportunity:
    [found] = [o for o in list_opportunities(conn, org.id) if o.kind == "same_brand"]
    return found


def test_same_brand_brief_targets_the_campaign_brand(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    brief = counter.request.brief
    assert (brief.brand, brief.category) == ("Wolt", "food_delivery")
    assert brief.budget_eur == build_budget(campaign.est_spend_eur, "mid")
    assert brief.objectives == [
        "Continue Wolt's creator campaign with new faces",
        "Angle that worked: Late-night food",
    ]
    assert counter.match_context == ("Key messages: #adorpeWolt", "Wolt is a food delivery brand")
    assert counter.campaign_id == campaign.id


def test_same_brand_brief_without_angle(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute(
        "UPDATE campaigns SET angle_summary = '', key_messages_json = '[]' WHERE org_id = ?",
        (org.id,),
    )
    conn.commit()
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    assert counter.request.brief.objectives == ["Continue Wolt's creator campaign with new faces"]
    assert counter.match_context == ("Wolt is a food delivery brand",)


def test_same_brand_build_blocks_no_campaign_creator(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    assert counter.blocked == {}


def test_same_brand_chips_are_the_brands_own_competitors(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Wolt", category="food_delivery", competitors=["Glovo", "Bolt Food"]),
    )
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    assert counter.request.competitors == ["Glovo", "Bolt Food"]


def test_competitor_build_unchanged(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    assert wolt.kind == "competitor"
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    assert counter.request.brief.brand == "Glovo"
    assert counter.blocked


# --- Angle and key messages drive the match (#159) -----------------------------------------


class KeywordTone:
    """A tone-fit model for tests: 0.9 when a creator's tone summary shares a word with the
    brief's objectives, else 0.1. Deterministic, no network."""

    @property
    def model_id(self) -> str:
        return "keyword-tone"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        data = json.loads(user)
        words = set(re.findall(r"\w{3,}", " ".join(data["brief"]["objectives"]).casefold()))
        fits = [
            {
                "creator_id": c["creator_id"],
                "tone_fit": 0.9 if words & set(re.findall(r"\w{3,}", c["tone_summary"])) else 0.1,
            }
            for c in data["creators"]
        ]
        return json.dumps({"fits": fits})


def build_once(org: Organization, opportunity_id: int) -> Offer:
    async def run() -> list[RunEvent]:
        return [
            e
            async for e in run_counter_campaign(org.id, opportunity_id, TODAY, MEDIA, KeywordTone())
        ]

    events = asyncio.run(run())
    offer_id = events[-1].result_id
    assert offer_id is not None, events[-1]
    with closing(connect()) as conn:
        offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    return offer


def test_different_angles_give_different_tier1_orders(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    for name, tone in (("Sporty", "gym sweat workouts"), ("Scent", "perfume fragrance elegance")):
        cid = priced_creator(conn, org.id, name, 100_000, 10.0)
        conn.execute("UPDATE creators SET tone_summary = ? WHERE id = ?", (tone, cid))
    conn.commit()
    pitch = same_brand(conn, org)
    orders: list[list[str]] = []
    for angle in ("Stops sweat at the gym", "An iconic perfume fragrance"):
        conn.execute("DELETE FROM offers")
        conn.execute(
            "UPDATE campaigns SET angle_summary = ?, key_messages_json = '[]' WHERE org_id = ?",
            (angle, org.id),
        )
        conn.commit()
        offer = build_once(org, pitch.id)
        names = [c.name for c in offer.tier1.creators if c.name in {"Sporty", "Scent"}]
        assert len(names) == 2
        orders.append(names)
    assert orders == [["Sporty", "Scent"], ["Scent", "Sporty"]]


# --- Review fixes (#196) --------------------------------------------------------------------


def first_step_detail(org: Organization, opportunity_id: int) -> str:
    async def run() -> list[RunEvent]:
        return [
            e
            async for e in run_counter_campaign(org.id, opportunity_id, TODAY, MEDIA, KeywordTone())
        ]

    events = asyncio.run(run())
    return next(
        e.detail for e in events if e.step == "build_synthetic_brief" and e.status == "done"
    )


def test_default_target_is_flagged_on_the_brief(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    brief = build_counter_brief(conn, org.id, wolt.id, MEDIA).request.brief
    assert brief.target_default == "food delivery"
    # a measured target carries no flag
    store_estimate(
        conn,
        creator_id(conn, org, "Ana"),
        Audience(
            source="estimated",
            age_band_shares={"18-24": 0.7, "25-34": 0.3},
            country_shares={"RO": 1.0},
            language_mix={},
        ),
    )
    scan(org)
    brief = build_counter_brief(conn, org.id, glovo(conn, org).id, MEDIA).request.brief
    assert brief.target_default is None


def test_a_floor_spend_is_not_a_measured_spend(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    # the stored spend is the rival's high-tier floor (5000), no creator price known
    conn.execute("UPDATE campaigns SET est_spend_eur = 5000, spend_is_floor = 1")
    conn.execute("UPDATE sponsor_catalog SET budget_tier = 'low' WHERE brand = 'Glovo'")
    conn.commit()
    counter = build_counter_brief(conn, org.id, wolt.id, MEDIA)
    low_floor = build_budget(None, "low")
    assert counter.request.brief.budget_eur == low_floor < 5000  # not the rival's 5000
    assert counter.budget_is_floor and counter.spend_is_floor
    assert counter.budget_tier == "low"
    detail = first_step_detail(org, wolt.id)
    assert "no measured spend; budget is the low-tier floor" in detail
    assert "5,000" not in detail


def test_a_floor_spend_for_a_brand_outside_the_catalog_uses_the_low_tier(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET est_spend_eur = 2500, spend_is_floor = 1")
    conn.execute("DELETE FROM sponsor_catalog WHERE brand = 'Wolt'")
    conn.commit()
    counter = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA)
    assert counter.budget_tier == "low"  # floor tier: product decision for Raul
    assert counter.request.brief.budget_eur == build_budget(None, "low")


def test_budget_text_keeps_the_spend_and_the_floor_apart(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET est_spend_eur = 300, spend_is_floor = 0")
    conn.commit()
    detail = first_step_detail(org, wolt.id)
    assert "budget €5,000.00 (high-tier floor; estimated rival spend €300.00 is below it)" in detail


class RecordingTone(KeywordTone):
    def __init__(self) -> None:
        self.seen: list[list[str]] = []

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.seen.append(json.loads(user)["brief"]["objectives"])
        return super().generate(system, user, schema)


def test_match_context_reaches_the_match_but_not_the_offer(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE creators SET tone_summary = 'late night food humour'")
    conn.commit()
    tone = RecordingTone()

    async def run() -> list[RunEvent]:
        return [e async for e in run_counter_campaign(org.id, wolt.id, TODAY, MEDIA, tone)]

    events = asyncio.run(run())
    offer_id = events[-1].result_id
    assert offer_id is not None
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    assert offer.parsed_brief.objectives == [
        "Reach the audience Wolt reached with 2 creators",
        "Differentiate from Wolt's angle: Late-night food",
    ]
    assert offer.parsed_brief.target_default == "food delivery"
    assert any("Glovo is a food delivery brand" in o for seen in tone.seen for o in seen)
    shared = shared_offer(offer, org.name)
    assert "Glovo is a food delivery brand" not in " ".join(shared.objectives)
    assert shared.target_default == "food delivery"


def test_a_cache_miss_in_demo_mode_is_a_noted_loss_not_a_crash(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The counter build's tone-fit request changed with #159: a build cached before it misses
    under DEMO_MODE. The run still finishes, and its match step says what is missing."""
    conn.execute("UPDATE creators SET tone_summary = 'late night food humour'")
    conn.commit()
    monkeypatch.setenv("DEMO_MODE", "1")

    async def run() -> list[RunEvent]:
        return [e async for e in run_counter_campaign(org.id, wolt.id, TODAY, MEDIA, Unreachable())]

    events = asyncio.run(run())
    assert events[-1].status == "done" and events[-1].result_id is not None
    match = next(e for e in events if e.step == "match_creators" and e.status == "done")
    assert "tone fit unavailable" in match.detail
