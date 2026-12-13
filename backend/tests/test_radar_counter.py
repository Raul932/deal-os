import asyncio
import sqlite3

import pytest

from app.graphs.radar import BUILD_LOCKS, build_counter_brief, run_counter_campaign, run_scan
from app.models.schemas import Audience, Opportunity, Organization, RunEvent, SponsorCreate
from app.services.audience import combined_target, store_estimate
from app.services.offers import get_offer, save_offer
from app.services.orgs import add_sponsor, create_org
from app.services.pricing import counter_budget
from app.services.radar import list_campaigns, list_opportunities
from tests.test_inbound import Unreachable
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
    assert brief.budget_eur == counter_budget(campaign.est_spend_eur or 0.0)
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


def test_brief_without_audience_data_has_no_target(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    brief = build_counter_brief(conn, org.id, wolt.id, MEDIA).request.brief
    assert (brief.target_age_bands, brief.target_countries) == ([], [])


def test_brief_objectives_carry_the_rival_angle(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    brief = build_counter_brief(conn, org.id, wolt.id, MEDIA).request.brief
    assert brief.objectives == [
        "Reach the audience Wolt reached with 2 creators",
        "Differentiate from Wolt's angle: Late-night food",
    ]


def test_empty_angle_gives_no_differentiate_line(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET angle_summary = '  ' WHERE org_id = ?", (org.id,))
    conn.commit()
    brief = build_counter_brief(conn, org.id, wolt.id, MEDIA).request.brief
    assert brief.objectives == ["Reach the audience Wolt reached with 2 creators"]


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
    assert brief.budget_eur == counter_budget(campaign.est_spend_eur or 0.0)
    assert brief.objectives == [
        "Continue Wolt's creator campaign with new faces",
        "Angle that worked: Late-night food",
    ]
    assert counter.campaign_id == campaign.id


def test_same_brand_brief_without_angle(
    conn: sqlite3.Connection, org: Organization, wolt: Opportunity
) -> None:
    conn.execute("UPDATE campaigns SET angle_summary = '' WHERE org_id = ?", (org.id,))
    conn.commit()
    brief = build_counter_brief(conn, org.id, same_brand(conn, org).id, MEDIA).request.brief
    assert brief.objectives == ["Continue Wolt's creator campaign with new faces"]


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
