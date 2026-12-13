import sqlite3

import pytest

from app.graphs.radar import STEPS, build_radar_graph, load_paid_posts, run_scan, scan_state
from app.models.schemas import Organization, ScanCounts, SponsorCreate
from app.services.cache import JsonValue
from app.services.catalog_suggestions import list_suggestions
from app.services.llm import LlmConfigError
from app.services.orgs import add_sponsor, create_org
from app.services.radar import (
    campaign_opportunity,
    get_campaign,
    list_campaigns,
    list_opportunities,
)
from tests.test_llm import FakeClient
from tests.test_radar import TODAY, creator, paid

ANSWER = '{"angle": "Late-night food", "key_messages": ["#adorpeWolt"]}'


class NoKey:
    @property
    def model_id(self) -> str:
        return "no-key"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise LlmConfigError("GEMINI_API_KEY is not set")


def seed_wolt_campaign(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Wolt", category="food_delivery", competitors=["Glovo", "Bolt Food"]),
    )
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Glovo", category="food_delivery", budget_tier="high")
    )
    ana = creator(conn, org, "Ana", 200_000)
    bogdan = creator(conn, org, "Bogdan", 60_000)
    paid(conn, ana, 10, 400_000, caption="Comanda noaptea #adorpeWolt")
    paid(conn, bogdan, 4, 300_000, caption="Mancare #adorpeWolt")


def test_graph_has_the_four_steps() -> None:
    nodes = set(build_radar_graph().get_graph().nodes)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    assert set(STEPS) <= nodes


def test_run_scan_end_to_end(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    counts = run_scan(org.id, TODAY, FakeClient([ANSWER]))
    assert counts == ScanCounts(exposures_scanned=2, campaigns=1, opportunities=3)
    [found] = list_campaigns(conn, org.id, "http://test/")
    assert (found.brand, found.angle_summary, found.key_messages) == (
        "Wolt",
        "Late-night food",
        ["#adorpeWolt"],
    )
    assert sorted((o.kind, o.brand) for o in list_opportunities(conn, org.id)) == [
        ("competitor", "Bolt Food"),
        ("competitor", "Glovo"),
        ("same_brand", "Wolt"),
    ]


def test_run_scan_twice_keeps_ids(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    before = ([c.id for c in list_campaigns(conn, org.id, "/")], list_opportunities(conn, org.id))
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    after = ([c.id for c in list_campaigns(conn, org.id, "/")], list_opportunities(conn, org.id))
    assert after == before


def test_run_scan_surfaces_llm_errors(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    with pytest.raises(LlmConfigError):
        run_scan(org.id, TODAY, NoKey())


def test_demo_mode_scan_replays_a_failed_summary(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_wolt_campaign(conn, org)
    bad = '{"angle": "Reached 2 million people", "key_messages": []}'
    assert run_scan(org.id, TODAY, FakeClient([bad, bad])).campaigns == 1
    monkeypatch.setenv("DEMO_MODE", "1")
    again = FakeClient([])
    assert run_scan(org.id, TODAY, again).campaigns == 1
    assert again.calls == []
    [found] = list_campaigns(conn, org.id, "/")
    assert found.angle_summary == ""


def test_get_campaign_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    [listed] = list_campaigns(conn, org.id, "/")
    found = get_campaign(conn, org.id, listed.id, "/")
    assert found == listed
    assert found is not None and found.brand == "Wolt" and len(found.evidence) == 2
    other = create_org(conn, "Other Org")
    assert get_campaign(conn, other.id, listed.id, "/") is None
    assert get_campaign(conn, org.id, listed.id + 99, "/") is None


def test_campaign_opportunity_picks_best_or_named(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    [campaign] = list_campaigns(conn, org.id, "/")
    best = campaign_opportunity(conn, org.id, campaign.id, None)
    assert best == list_opportunities(conn, org.id)[0]
    named = campaign_opportunity(conn, org.id, campaign.id, "Bolt Food")
    assert named is not None and named.brand == "Bolt Food"
    assert campaign_opportunity(conn, org.id, campaign.id, "Pepsi") is None
    other = create_org(conn, "Other Org")
    assert campaign_opportunity(conn, other.id, campaign.id, None) is None


def test_get_campaign_include_past(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    [listed] = list_campaigns(conn, org.id, "/")
    conn.execute("UPDATE campaigns SET is_current = 0 WHERE id = ?", (listed.id,))
    conn.commit()
    assert get_campaign(conn, org.id, listed.id, "/") is None
    past = get_campaign(conn, org.id, listed.id, "/", include_past=True)
    assert past is not None and past.brand == "Wolt"


def test_confirmed_lead_makes_a_campaign(conn: sqlite3.Connection, org: Organization) -> None:
    """#161: a rep confirms a suspected story; the next scan makes it a campaign."""
    from app.services.radar_leads import confirm_leads
    from tests.test_radar_leads import item, outsider

    story = item(conn, outsider(conn, org, "Alina"), "story-1", day="2026-12-11")
    confirm_leads(conn, org.id, [story], "Link sticker to the shop")
    assert run_scan(org.id, TODAY, FakeClient([ANSWER, "{}", "{}"])).campaigns == 1
    [found] = list_campaigns(conn, org.id, "http://test/")
    assert found.brand == "tasihomestudio"
    [evidence] = found.evidence
    assert (evidence.content_item_id, evidence.matched_text) == (story, "Link sticker to the shop")


def test_paid_posts_use_the_catalog_name_for_a_handle(
    conn: sqlite3.Connection, org: Organization
) -> None:  # #162
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Smile Provide", category="beauty", name_variants=["getsmileprovide"]),
    )
    ana = creator(conn, org, "Ana", 200_000)
    paid(conn, ana, 5, 100_000, brand="getsmileprovide", category="uncategorized")
    paid(conn, ana, 3, 100_000, brand="Smile Provide", category="beauty")
    assert {p.brand for p in load_paid_posts(conn, org.id)} == {"Smile Provide"}


def test_scan_suggests_a_sponsor_for_a_campaign_brand_outside_the_catalog(
    conn: sqlite3.Connection, org: Organization
) -> None:  # #162
    ana = creator(conn, org, "Ana", 200_000)
    paid(conn, ana, 5, 100_000, brand="feetzandco", category="uncategorized")
    feetz = (
        '{"category": "fashion", "competitors": ["Happy Socks"], "adjacent_categories": [],'
        ' "cooldown_days": 60, "name_variants": ["Feetz & Co"]}'
    )
    run_scan(org.id, TODAY, FakeClient([ANSWER, feetz]))
    [found] = list_suggestions(conn, org.id)
    assert (found.brand, found.source, found.campaign_brand) == (
        "Feetz & Co",
        "model",
        "feetzandco",
    )


def test_scan_survives_a_failed_suggestion(conn: sqlite3.Connection, org: Organization) -> None:
    ana = creator(conn, org, "Ana", 200_000)
    paid(conn, ana, 5, 100_000, brand="feetzandco", category="uncategorized")
    assert run_scan(org.id, TODAY, FakeClient([ANSWER, "{}", "{}"])).campaigns == 1
    assert list_suggestions(conn, org.id) == []


def test_dry_run_writes_no_suggestion(conn: sqlite3.Connection, org: Organization) -> None:
    ana = creator(conn, org, "Ana", 200_000)
    paid(conn, ana, 5, 100_000, brand="feetzandco", category="uncategorized")
    scan_state(org.id, TODAY, FakeClient([ANSWER]), save=False)
    assert list_suggestions(conn, org.id) == []
