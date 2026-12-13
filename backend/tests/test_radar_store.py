import sqlite3
from datetime import date, datetime

import pytest

from app.models.db import connect
from app.models.schemas import CampaignCreator, Organization
from app.services.orgs import create_org
from app.services.radar import (
    CampaignDraft,
    OpportunityDraft,
    list_campaigns,
    list_opportunities,
    save_campaigns,
    save_scan,
)
from tests.test_inbound import _creator, add_exposure  # pyright: ignore[reportPrivateUsage]

MEDIA = "http://test/"


def exposures(conn: sqlite3.Connection, org_id: int, count: int) -> list[int]:
    ana = _creator(conn, org_id, f"Ana {org_id}")
    return [
        add_exposure(conn, ana, "Wolt", "food_delivery", "paid_ad", datetime(2026, 12, 1 + i, 12))
        for i in range(count)
    ]


def campaign(ids: list[int], brand: str = "Wolt", views: int = 800_000) -> CampaignDraft:
    return CampaignDraft(
        brand=brand,
        category="food_delivery",
        creators=[CampaignCreator(creator_id=1, name="Ana", is_roster=False, views=views)],
        first_seen=date(2026, 12, 1),
        last_seen=date(2026, 12, 1 + len(ids) - 1),
        total_views=views,
        est_spend_eur=2600.0,
        exposure_ids=sorted(ids),
        angle_summary="Late-night food",
        key_messages=["#adorpeWolt"],
    )


def opportunity(brand: str, score: float, index: int = 0) -> OpportunityDraft:
    return OpportunityDraft(
        campaign_index=index,
        brand=brand,
        category="food_delivery",
        is_active=False,
        budget_tier="high",
        score=score,
        why_now=f"{brand} why",
        est_budget_eur=2600.0,
        campaign_brand_is_partner=True,
    )


def test_save_and_list_round_trip(conn: sqlite3.Connection, org: Organization) -> None:
    ids = exposures(conn, org.id, 2)
    [campaign_id] = save_scan(
        conn, org.id, [campaign(ids)], [opportunity("Bolt Food", 0.4), opportunity("Glovo", 0.9)]
    )
    [found] = list_campaigns(conn, org.id, MEDIA)
    assert found.id == campaign_id
    assert (found.brand, found.category, found.total_views) == ("Wolt", "food_delivery", 800_000)
    assert (found.first_seen, found.last_seen) == (date(2026, 12, 1), date(2026, 12, 2))
    assert found.est_spend_eur == 2600.0 and found.est_spend_is_estimate is True
    assert (found.angle_summary, found.key_messages) == ("Late-night food", ["#adorpeWolt"])
    assert [c.name for c in found.creators] == ["Ana"]
    assert [e.id for e in found.evidence] == ids
    opps = list_opportunities(conn, org.id)
    assert [o.brand for o in opps] == ["Glovo", "Bolt Food"]
    assert all(o.campaign_id == campaign_id and o.campaign_brand == "Wolt" for o in opps)
    assert all(o.campaign_brand_is_partner for o in opps)


def test_rescan_keeps_campaign_and_opportunity_ids(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 3)
    opps = [opportunity("Glovo", 0.9), opportunity("Bolt Food", 0.4)]
    [first] = save_scan(conn, org.id, [campaign(ids[:2])], opps)
    before = {o.brand: o.id for o in list_opportunities(conn, org.id)}
    [second] = save_scan(
        conn, org.id, [campaign(ids, views=900_000)], [opportunity("Glovo", 0.7), opps[1]]
    )
    assert second == first
    after = {o.brand: o.id for o in list_opportunities(conn, org.id)}
    assert after == before
    [found] = list_campaigns(conn, org.id, MEDIA)
    assert found.total_views == 900_000 and len(found.evidence) == 3
    assert {o.brand: o.score for o in list_opportunities(conn, org.id)}["Glovo"] == 0.7


def test_rescan_drops_opportunities_no_longer_found(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 2)
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9), opportunity("Bolt", 0.4)])
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9)])
    assert [o.brand for o in list_opportunities(conn, org.id)] == ["Glovo"]


def test_rescan_drops_gone_campaign_and_its_opportunities(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 2)
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9)])
    save_scan(conn, org.id, [], [])
    assert list_campaigns(conn, org.id, MEDIA) == []
    assert list_opportunities(conn, org.id) == []
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 0


def test_campaign_referenced_by_offer_is_kept_hidden(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 2)
    [campaign_id] = save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9)])
    conn.execute(
        "INSERT INTO offers (org_id, source, brand, category, source_campaign_id, created_at)"
        " VALUES (?, 'radar', 'Glovo', 'food_delivery', ?, '2026-12-12')",
        (org.id, campaign_id),
    )
    conn.commit()
    save_scan(conn, org.id, [], [])
    row = conn.execute("SELECT is_current FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    assert row["is_current"] == 0
    assert list_campaigns(conn, org.id, MEDIA) == []
    assert list_opportunities(conn, org.id) == []


def test_new_cluster_of_same_brand_gets_a_new_id(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 4)
    [old] = save_scan(conn, org.id, [campaign(ids[:2])], [])
    [kept, new] = save_scan(conn, org.id, [campaign(ids[:2]), campaign(ids[2:])], [])
    assert kept == old and new != old


def test_lists_only_the_orgs_rows(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    save_scan(conn, org.id, [campaign(exposures(conn, org.id, 2))], [opportunity("Glovo", 0.9)])
    save_scan(conn, other.id, [campaign(exposures(conn, other.id, 2), brand="eMAG")], [])
    assert [c.brand for c in list_campaigns(conn, org.id, MEDIA)] == ["Wolt"]
    assert [c.brand for c in list_campaigns(conn, other.id, MEDIA)] == ["eMAG"]
    assert [o.brand for o in list_opportunities(conn, org.id)] == ["Glovo"]
    assert list_opportunities(conn, other.id) == []


def test_save_scan_takes_the_write_lock_before_reading(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 2)
    other = connect()
    other.execute("PRAGMA busy_timeout = 0")
    try:
        other.execute("BEGIN IMMEDIATE")  # a scan already holds the write lock
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            save_scan(conn, org.id, [campaign(ids)], [])
    finally:
        other.rollback()
        other.close()
    assert list_campaigns(conn, org.id, MEDIA) == []


def test_opportunity_ids_are_never_reused(conn: sqlite3.Connection, org: Organization) -> None:
    ids = exposures(conn, org.id, 2)
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9), opportunity("Bolt", 0.4)])
    last = max(o.id for o in list_opportunities(conn, org.id))
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9)])
    save_scan(conn, org.id, [campaign(ids)], [opportunity("Glovo", 0.9), opportunity("Uber", 0.1)])
    assert [o.id for o in list_opportunities(conn, org.id) if o.brand == "Uber"] > [last]


def test_views_estimated_round_trip(conn: sqlite3.Connection, org: Organization) -> None:  # #114
    from dataclasses import replace

    estimated = replace(campaign(exposures(conn, org.id, 1)), views_estimated=True)
    save_scan(conn, org.id, [estimated], [])
    [saved] = list_campaigns(conn, org.id, "/")
    assert saved.views_estimated is True
    save_scan(conn, org.id, [replace(estimated, views_estimated=False)], [])
    [saved] = list_campaigns(conn, org.id, "/")
    assert saved.views_estimated is False


def test_save_campaigns_keeps_the_rest_of_the_feed(
    conn: sqlite3.Connection, org: Organization
) -> None:
    wolt = exposures(conn, org.id, 2)
    glovo = add_exposure(
        conn,
        _creator(conn, org.id, "Bia"),
        "Glovo",
        "food_delivery",
        "paid_ad",
        datetime(2026, 12, 3, 12),
    )
    save_scan(
        conn,
        org.id,
        [campaign(wolt), campaign([glovo], brand="Glovo")],
        [
            opportunity("Bolt Food", 0.4),
            opportunity("Glovo", 0.9, index=0),
            opportunity("Wolt", 0.5, index=1),
        ],
    )
    elfi = add_exposure(
        conn,
        _creator(conn, org.id, "Vlad"),
        "Elfi",
        "uncategorized",
        "paid_ad",
        datetime(2026, 12, 4, 12),
    )
    [elfi_id] = save_campaigns(
        conn, org.id, [campaign([elfi], brand="Elfi")], [opportunity("Elfi", 0.3)]
    )
    assert sorted(c.brand for c in list_campaigns(conn, org.id, MEDIA)) == ["Elfi", "Glovo", "Wolt"]
    opps = list_opportunities(conn, org.id)
    assert len(opps) == 4
    assert [o.campaign_id for o in opps if o.brand == "Elfi"] == [elfi_id]


def test_save_campaigns_updates_a_campaign_that_shares_a_ledger_row(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = exposures(conn, org.id, 3)
    [first] = save_scan(conn, org.id, [campaign(ids[:2])], [opportunity("Glovo", 0.9)])
    [glovo] = list_opportunities(conn, org.id)
    [again] = save_campaigns(
        conn, org.id, [campaign(ids, views=900_000)], [opportunity("Glovo", 0.8)]
    )
    assert again == first
    [found] = list_campaigns(conn, org.id, MEDIA)
    assert found.total_views == 900_000 and [e.id for e in found.evidence] == ids
    [same] = list_opportunities(conn, org.id)
    assert same.id == glovo.id and same.score == 0.8
