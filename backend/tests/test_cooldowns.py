"""Roster cooldowns that end within 30 days, for `GET /api/radar/cooldowns` (#35)."""

import sqlite3
from datetime import timedelta

from app.models.schemas import Organization, SponsorCreate
from app.services.creators import expiring_cooldowns
from app.services.orgs import add_sponsor
from tests.test_radar import TODAY, creator, paid


def roster(
    conn: sqlite3.Connection, org: Organization, name: str, *, is_roster: bool = True
) -> int:
    creator_id = creator(conn, org, name, 100_000)
    conn.execute("UPDATE creators SET is_roster = ? WHERE id = ?", (int(is_roster), creator_id))
    conn.commit()
    return creator_id


def wolt_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Wolt", category="food_delivery", cooldown_days=60)
    )


def test_expiring_window(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    in_29 = roster(conn, org, "Ana")
    paid(conn, in_29, 60 - 29, 1000)
    paid(conn, roster(conn, org, "Bogdan"), 60 - 31, 1000)
    paid(conn, roster(conn, org, "Cristi"), 61, 1000)
    today_ends = roster(conn, org, "Dana")
    paid(conn, today_ends, 60, 1000)

    found = expiring_cooldowns(conn, org.id, TODAY)

    assert [(c.creator_name, c.brand, c.ends_at, c.days_left) for c in found] == [
        ("Dana", "Wolt", TODAY, 0),
        ("Ana", "Wolt", TODAY + timedelta(days=29), 29),
    ]


def test_thirty_days_is_listed(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    paid(conn, roster(conn, org, "Ana"), 60 - 30, 1000)
    assert [c.days_left for c in expiring_cooldowns(conn, org.id, TODAY)] == [30]


def test_non_roster_excluded(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    paid(conn, roster(conn, org, "Ana", is_roster=False), 60 - 29, 1000)
    assert expiring_cooldowns(conn, org.id, TODAY) == []


def test_latest_paid_ad_wins(conn: sqlite3.Connection, org: Organization) -> None:
    wolt_catalog(conn, org)
    ana = roster(conn, org, "Ana")
    paid(conn, ana, 70, 1000)
    paid(conn, ana, 40, 1000)
    [found] = expiring_cooldowns(conn, org.id, TODAY)
    assert found.days_left == 20


def test_uncatalogued_brand_uses_default(conn: sqlite3.Connection, org: Organization) -> None:
    paid(conn, roster(conn, org, "Ana"), 35, 1000, brand="Pepsi", category="soft_drinks")
    [found] = expiring_cooldowns(conn, org.id, TODAY)
    assert (found.brand, found.days_left) == ("Pepsi", 25)
