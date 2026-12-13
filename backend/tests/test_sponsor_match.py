import sqlite3
from datetime import datetime
from itertools import count

from app.graphs.production import AffinityBrand, CastConflicts, sponsor_match
from app.models.schemas import (
    BlockedBrand,
    BudgetTier,
    Exposure,
    Organization,
    Sponsor,
    SponsorCreate,
)
from app.services.orgs import add_sponsor, list_sponsors

_ids = count(1)


def sponsor(brand: str, category: str, tier: BudgetTier = "mid") -> Sponsor:
    return Sponsor(
        id=next(_ids),
        brand=brand,
        category=category,
        competitors=[],
        adjacent_categories=[],
        cooldown_days=60,
        budget_tier=tier,
        is_ecosystem_partner=False,
        name_variants=[],
    )


def exposure(brand: str) -> Exposure:
    return Exposure(
        id=1,
        creator_id=1,
        creator_name="Theo Zeciu",
        brand=brand,
        category="food_delivery",
        exposure_type="paid_ad",
        platform="tiktok",
        post_url="https://www.tiktok.com/@theo/video/1",
        posted_at=datetime(2026, 12, 9, 18),
        evidence_url="https://www.tiktok.com/@theo/video/1",
    )


CATALOG = [
    sponsor("Uber Eats", "food_delivery", "mid"),
    sponsor("Wolt", "food_delivery", "high"),
    sponsor("Glovo", "food_delivery", "high"),
    sponsor("Bolt Food", "food_delivery", "high"),
    sponsor("Tazz", "food_delivery", "low"),
    sponsor("Coca-Cola", "soft_drinks", "high"),
    sponsor("Pepsi", "soft_drinks", "high"),
]


def blocks(category: str, *brands: str) -> dict[str, list[BlockedBrand]]:
    return {
        category: [BlockedBrand(brand=b, reason="r", exposure=exposure("Wolt")) for b in brands]
    }


def wolt_conflict() -> CastConflicts:
    return CastConflicts(
        blocked=blocks("food_delivery", "Glovo", "Bolt Food", "Uber Eats", "Tazz"),
        affinity={
            "wolt": AffinityBrand(
                brand="Wolt",
                reason="Paid Wolt post by Theo Zeciu 3 days ago",
                exposure=exposure("Wolt"),
            )
        },
        incumbents={"food_delivery": ["Wolt"]},
    )


def test_sponsor_match_top_three_from_catalog_category() -> None:
    result = sponsor_match("food_delivery", CATALOG, CastConflicts())

    assert len(result) == 3
    food = {s.brand for s in CATALOG if s.category == "food_delivery"}
    assert {s.brand for s in result} <= food
    assert [s.brand for s in result] == ["Bolt Food", "Glovo", "Wolt"]  # high tier, by name
    assert not any(s.is_affinity for s in result)
    assert result[0].reason == "food_delivery sponsor, high budget"


def test_sponsor_match_drops_blocked_and_puts_incumbent_first() -> None:
    result = sponsor_match("food_delivery", CATALOG, wolt_conflict())

    assert [s.brand for s in result] == ["Wolt"]
    assert result[0].is_affinity
    assert "High-Conversion" in result[0].reason
    assert "Theo Zeciu" in result[0].reason


def test_sponsor_match_affinity_ranks_above_tier() -> None:
    conflicts = CastConflicts(
        affinity={
            "tazz": AffinityBrand(brand="Tazz", reason="Paid Tazz post", exposure=exposure("Tazz"))
        }
    )
    result = sponsor_match("food_delivery", CATALOG, conflicts)

    assert [s.brand for s in result] == ["Tazz", "Bolt Food", "Glovo"]
    assert [s.is_affinity for s in result] == [True, False, False]


def test_sponsor_match_never_returns_blocked() -> None:
    conflicts = CastConflicts(blocked=blocks("food_delivery", "Wolt", "Glovo", "Bolt Food"))
    result = sponsor_match("food_delivery", CATALOG, conflicts)
    assert [s.brand for s in result] == ["Uber Eats", "Tazz"]

    everyone = [s.brand for s in CATALOG if s.category == "food_delivery"]
    assert (
        sponsor_match(
            "food_delivery", CATALOG, CastConflicts(blocked=blocks("food_delivery", *everyone))
        )
        == []
    )


def test_sponsor_match_blocks_only_their_category() -> None:
    conflicts = CastConflicts(blocked=blocks("soft_drinks", "Pepsi"))
    assert {s.brand for s in sponsor_match("soft_drinks", CATALOG, conflicts)} == {"Coca-Cola"}
    assert len(sponsor_match("food_delivery", CATALOG, conflicts)) == 3


def test_sponsor_match_empty_category() -> None:
    assert sponsor_match("telecom", CATALOG, CastConflicts()) == []


def test_slot_suggestions_include_a_market_brand(  # #182 AC 4
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    sponsors = list_sponsors(conn, org.id)
    assert not sponsors[0].is_roster_sponsor
    result = sponsor_match("soft_drinks", sponsors, CastConflicts())
    assert [b.brand for b in result] == ["Pepsi"]
