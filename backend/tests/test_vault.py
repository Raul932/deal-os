import json
import sqlite3
from collections.abc import Sequence

from app.models.schemas import Organization
from app.services.orgs import create_org
from app.services.vault import query_vault, slot_from_row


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
) -> int:
    blocked_json = json.dumps([{"brand": b, "reason": "conflict"} for b in blocked])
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

    slots = query_vault(conn, org.id, "soft_drinks", ["energy_drinks"], "Pepsi")

    assert [s.id for s in slots] == [own, adjacent]


def test_query_vault_orders_by_fit_then_value(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Film A")
    low_fit = add_slot(conn, film, "soft_drinks", fit=2, value=9000)
    cheap = add_slot(conn, film, "soft_drinks", fit=3, value=1000)
    dear = add_slot(conn, film, "soft_drinks", fit=3, value=4000)
    no_fit = add_slot(conn, film, "soft_drinks", fit=None, value=99000)

    slots = query_vault(conn, org.id, "soft_drinks", [], "Pepsi")

    assert [s.id for s in slots] == [dear, cheap, low_fit, no_fit]


def test_query_vault_leaves_out_unsafe_and_blocked(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    add_slot(conn, film, "soft_drinks", safety=True)
    blocked = add_slot(conn, film, "soft_drinks", blocked=["pepsi"])

    assert query_vault(conn, org.id, "soft_drinks", [], "Pepsi") == []
    assert [s.id for s in query_vault(conn, org.id, "soft_drinks", [], "Fanta")] == [blocked]


def test_query_vault_category_case_insensitive(conn: sqlite3.Connection, org: Organization) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "Soft_Drinks")
    assert [s.id for s in query_vault(conn, org.id, "soft_drinks", [], "Pepsi")] == [slot]


def test_query_vault_no_categories_is_empty(conn: sqlite3.Connection, org: Organization) -> None:
    add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    assert query_vault(conn, org.id, None, [], "Pepsi") == []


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

    slot = slot_from_row(row)

    assert slot.production_title == "Buzz House"
    assert slot.production_type == "youtube_show"
    assert slot.source_lines == ["A: Hi.", "B: Hello."]
    assert slot.is_internal is True
    assert slot.internal_kind == "owned_event"
    assert slot.offer_ids == [4, 7]
    assert slot.rewrite is not None and slot.rewrite.hero_lines == ["c"]
    assert slot.previews == []
    assert slot.blocked_brands == []
