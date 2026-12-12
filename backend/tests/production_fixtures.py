"""Test data for the production cast checks (#26): creators, their paid posts and a small
sponsor catalog shaped like `seed/brands.csv`."""

import sqlite3
from datetime import date
from itertools import count

from app.models.schemas import CreatorCreate, SponsorCreate
from app.services.orgs import add_creator, add_sponsor

TODAY = date(2026, 12, 12)
MEDIA_BASE = "http://testserver/"

_post_ids = count(1)


def make_creator(conn: sqlite3.Connection, org_id: int, name: str) -> int:
    creator, _ = add_creator(conn, org_id, CreatorCreate(name=name))
    return creator.id


def add_exposure(
    conn: sqlite3.Connection,
    creator_id: int,
    brand: str,
    category: str,
    posted_at: str,
    *,
    exposure_type: str = "paid_ad",
    post_url: str | None = None,
) -> int:
    """A ledger row with its own TikTok post. Returns the `brand_exposures` id."""
    external_id = str(next(_post_ids))
    url = post_url or f"https://www.tiktok.com/@x/video/{external_id}"
    item = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, posted_at)"
        " VALUES (?, 'tiktok', ?, ?, ?)",
        (creator_id, external_id, url, posted_at),
    ).lastrowid
    row = conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, posted_at) VALUES (?, ?, ?, ?, ?, ?)",
        (creator_id, item, brand, category, exposure_type, posted_at),
    ).lastrowid
    conn.commit()
    assert row is not None
    return row


def add_paid_exposure(
    conn: sqlite3.Connection,
    creator_id: int,
    brand: str,
    category: str,
    posted_at: str,
    *,
    post_url: str | None = None,
) -> int:
    return add_exposure(conn, creator_id, brand, category, posted_at, post_url=post_url)


def seed_food_and_drinks(conn: sqlite3.Connection, org_id: int) -> None:
    """Wolt, Glovo, Bolt Food, Uber Eats (food_delivery), Coca-Cola, Pepsi (soft_drinks) and
    Lidl (grocery_retail), with the competitors and tiers of `seed/brands.csv`."""
    rows = [
        SponsorCreate(
            brand="Wolt",
            category="food_delivery",
            competitors=["Glovo", "Bolt Food", "Uber Eats"],
            budget_tier="high",
            name_variants=["Wolt România"],
        ),
        SponsorCreate(
            brand="Glovo",
            category="food_delivery",
            competitors=["Bolt Food", "Wolt", "Uber Eats"],
            budget_tier="high",
        ),
        SponsorCreate(
            brand="Bolt Food",
            category="food_delivery",
            competitors=["Glovo", "Wolt", "Uber Eats"],
            budget_tier="high",
        ),
        SponsorCreate(
            brand="Uber Eats",
            category="food_delivery",
            competitors=["Glovo", "Bolt Food", "Wolt"],
            budget_tier="mid",
        ),
        SponsorCreate(
            brand="Coca-Cola", category="soft_drinks", competitors=["Pepsi"], budget_tier="high"
        ),
        SponsorCreate(
            brand="Pepsi", category="soft_drinks", competitors=["Coca-Cola"], budget_tier="high"
        ),
        SponsorCreate(
            brand="Lidl", category="grocery_retail", competitors=["Kaufland"], budget_tier="high"
        ),
    ]
    for row in rows:
        add_sponsor(conn, org_id, row)
