import json
import sqlite3
from collections.abc import Sequence
from datetime import date

from app.models.schemas import Organization
from app.services.orgs import create_org
from app.services.severity import AskingBrand
from app.services.vault import query_vault, slot_from_row

TODAY = date(2026, 12, 12)


def asking(brand: str, *variants: str) -> AskingBrand:
    return AskingBrand(
        brand=brand,
        name_variants=(brand, *variants),
        competitors=(),
        cooldown_days=60,
        exclusions=(),
    )


def add_production(conn: sqlite3.Connection, org_id: int, title: str, type: str = "film") -> int:
    cur = conn.execute(
        "INSERT INTO productions (org_id, title, type, budget_eur, created_at)"
        " VALUES (?, ?, ?, 100000, '2026-12-12T10:00:00')",
        (org_id, title, type),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def add_slot(
    conn: sqlite3.Connection,
    production_id: int,
    category: str,
    *,
    status: str = "published",
    fit: int | None = 3,
    value: float = 5000.0,
    safety: bool = False,
    blocked: Sequence[str] = (),
    posted: str | None = None,
    posted_brand: str = "Coca-Cola",
) -> int:
    exposure = (
        {
            "id": 1,
            "creator_id": 1,
            "creator_name": "Theo",
            "brand": posted_brand,
            "category": category,
            "exposure_type": "paid_ad",
            "platform": "tiktok",
            "post_url": "https://www.tiktok.com/@x/video/1",
            "posted_at": posted,
            "evidence_url": "https://www.tiktok.com/@x/video/1",
        }
        if posted
        else None
    )
    blocked_json = json.dumps(
        [{"brand": b, "reason": "conflict", "exposure": exposure} for b in blocked]
    )
    cur = conn.execute(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " fit_score, safety_flag, value_eur, blocked_brands_json, status)"
        " VALUES (?, 1, 'INT. KITCHEN - DAY', ?, ?, ?, ?, ?, ?)",
        (production_id, category, fit, int(safety), value, blocked_json, status),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def test_query_vault_returns_only_published_org_slots_in_categories(
    conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other Org")
    film = add_production(conn, org.id, "Film A")
    adjacent = add_slot(conn, film, "energy_drinks")
    own = add_slot(conn, film, "soft_drinks", fit=2)
    add_slot(conn, film, "soft_drinks", status="draft")
    add_slot(conn, film, "soft_drinks", status="approved")
    add_slot(conn, film, "banking")
    add_slot(conn, add_production(conn, other.id, "Film B"), "soft_drinks")

    slots = query_vault(
        conn, org.id, "soft_drinks", ["energy_drinks"], asking("Pepsi"), TODAY, "http://testserver/"
    )

    assert [s.id for s in slots] == [own, adjacent]


def test_query_vault_orders_by_fit_then_value(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Film A")
    low_fit = add_slot(conn, film, "soft_drinks", fit=2, value=9000)
    cheap = add_slot(conn, film, "soft_drinks", fit=3, value=1000)
    dear = add_slot(conn, film, "soft_drinks", fit=3, value=4000)
    no_fit = add_slot(conn, film, "soft_drinks", fit=None, value=99000)

    slots = query_vault(
        conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/"
    )

    assert [s.id for s in slots] == [dear, cheap, low_fit, no_fit]


def test_query_vault_leaves_out_unsafe_and_blocked(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    add_slot(conn, film, "soft_drinks", safety=True)
    blocked = add_slot(conn, film, "soft_drinks", blocked=["pepsi"])

    assert (
        query_vault(conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/")
        == []
    )
    assert [
        s.id
        for s in query_vault(
            conn, org.id, "soft_drinks", [], asking("Fanta"), TODAY, "http://testserver/"
        )
    ] == [blocked]


def test_query_vault_category_case_insensitive(conn: sqlite3.Connection, org: Organization) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "Soft_Drinks")
    assert [
        s.id
        for s in query_vault(
            conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/"
        )
    ] == [slot]


def test_query_vault_no_categories_is_empty(conn: sqlite3.Connection, org: Organization) -> None:
    add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    assert query_vault(conn, org.id, None, [], asking("Pepsi"), TODAY, "http://testserver/") == []


def test_slot_from_row_maps_production_fields(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Buzz House", "youtube_show")
    slot_id = add_slot(conn, film, "soft_drinks")
    conn.execute(
        "UPDATE placement_slots SET source_lines_json = ?, is_internal = 1,"
        " internal_kind = 'owned_event', offer_ids_json = '[4, 7]',"
        " rewrites_json = ?, preview_paths_json = 'not json' WHERE id = ?",
        (
            json.dumps(["A: Hi.", "B: Hello."]),
            json.dumps({"original_lines": ["a"], "subtle_lines": ["b"], "hero_lines": ["c"]}),
            slot_id,
        ),
    )
    row = conn.execute(
        "SELECT s.*, p.title AS production_title, p.type AS production_type"
        " FROM placement_slots s JOIN productions p ON p.id = s.production_id WHERE s.id = ?",
        (slot_id,),
    ).fetchone()

    slot = slot_from_row(row, "http://testserver/")

    assert slot.production_title == "Buzz House"
    assert slot.production_type == "youtube_show"
    assert slot.source_lines == ["A: Hi.", "B: Hello."]
    assert slot.is_internal is True
    assert slot.internal_kind == "owned_event"
    assert slot.offer_ids == [4, 7]
    assert slot.rewrite is not None and slot.rewrite.hero_lines == ["c"]
    assert slot.previews == []
    assert slot.blocked_brands == []


def test_query_vault_blocked_brand_ignores_spaces_and_punctuation(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    add_slot(conn, film, "soft_drinks", blocked=["Coca Cola"])
    assert (
        query_vault(
            conn, org.id, "soft_drinks", [], asking("Coca-Cola"), TODAY, "http://testserver/"
        )
        == []
    )


def test_query_vault_blocked_brand_matches_name_variant(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    add_slot(conn, film, "soft_drinks", blocked=["Coke"])
    assert (
        query_vault(
            conn,
            org.id,
            "soft_drinks",
            [],
            asking("Coca-Cola", "Coke"),
            TODAY,
            "http://testserver/",
        )
        == []
    )


def test_query_vault_blocked_brand_resolves_catalog_alias(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """The slot blocks "Coke"; the brief says "Coca Cola"; only the catalog knows they match."""
    conn.execute(
        "INSERT INTO sponsor_catalog (org_id, brand, category, name_variants_json)"
        " VALUES (?, 'Coca-Cola', 'soft_drinks', '[\"Coke\"]')",
        (org.id,),
    )
    film = add_production(conn, org.id, "Film A")
    add_slot(conn, film, "soft_drinks", blocked=["Coke"])
    assert (
        query_vault(
            conn, org.id, "soft_drinks", [], asking("Coca Cola"), TODAY, "http://testserver/"
        )
        == []
    )
    assert (
        len(
            query_vault(
                conn, org.id, "soft_drinks", [], asking("Fanta"), TODAY, "http://testserver/"
            )
        )
        == 1
    )


def test_query_vault_respects_availability_dates(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    open_slot = add_slot(conn, film, "soft_drinks")
    ends_today = add_slot(conn, film, "soft_drinks")
    expired = add_slot(conn, film, "soft_drinks")
    future = add_slot(conn, film, "soft_drinks")
    for slot_id, start, end in [
        (ends_today, None, "2026-12-12"),
        (expired, None, "2026-11-30"),
        (future, "2026-12-13", None),
    ]:
        conn.execute(
            "UPDATE placement_slots SET available_from = ?, available_to = ? WHERE id = ?",
            (start, end, slot_id),
        )
    slots = query_vault(
        conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/"
    )
    assert sorted(s.id for s in slots) == sorted([open_slot, ends_today])


def test_query_vault_skips_a_malformed_slot(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Film A")
    good = add_slot(conn, film, "soft_drinks")
    bad_level = add_slot(conn, film, "soft_drinks")
    bad_date = add_slot(conn, film, "soft_drinks")
    bad_fit = add_slot(conn, film, "soft_drinks", fit=0)
    conn.execute("UPDATE placement_slots SET integration_level = 'huge' WHERE id = ?", (bad_level,))
    conn.execute(
        "UPDATE placement_slots SET available_from = '2026-12-12T10:00:00' WHERE id = ?",
        (bad_date,),
    )
    assert bad_fit != good
    slots = query_vault(
        conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/"
    )
    assert [s.id for s in slots] == [good]


def test_query_vault_ignores_a_block_past_its_cooldown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """S5: a saved block with a post as evidence expires with the cooldown (60 days by
    default); one inside it, or with no post, still blocks."""
    film = add_production(conn, org.id, "Film A")
    old = add_slot(conn, film, "soft_drinks", blocked=["Pepsi"], posted="2026-08-01T10:00:00")
    fresh = add_slot(conn, film, "soft_drinks", blocked=["Pepsi"], posted="2026-12-01T10:00:00")
    add_slot(conn, film, "soft_drinks", blocked=["Pepsi"])

    found = query_vault(
        conn, org.id, "soft_drinks", [], asking("Pepsi"), TODAY, "http://testserver/"
    )

    assert [s.id for s in found] == [old]
    assert fresh not in [s.id for s in found]
