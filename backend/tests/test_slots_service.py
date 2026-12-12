"""Saving an analysis: scenes and draft slots, keeping slots a human reviewed (#25, Task 2)."""

import sqlite3
from pathlib import Path

from app.graphs.production import PricedOpportunity
from app.models.schemas import Organization, SceneAnalysis, SceneOpportunity
from app.services.productions import create_production
from app.services.scenes import split_by_headings
from app.services.slots import budget_recovery, load_scenes, production_slots, save_analysis
from tests.test_vault import add_production, add_slot

SCRIPT_A = (Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt").read_text(
    encoding="utf-8"
)
SCENES_A = [
    SceneAnalysis(
        scene_number=s.scene_number,
        heading=s.heading,
        text=s.text,
        safety_flag=s.scene_number == 5,
        safety_reason="Alcohol" if s.scene_number == 5 else None,
    )
    for s in split_by_headings(SCRIPT_A)
]


def priced(scene: int, category: str, value: float, line: str = "A line.") -> PricedOpportunity:
    return PricedOpportunity(
        opportunity=SceneOpportunity(
            scene_number=scene,
            source_lines=[line],
            category=category,
            integration_level="prop",
            character="TUDOR",
            fit_score=8,
            fit_reason="Keeps the joke.",
            safety_flag=False,
        ),
        value_eur=value,
        cast_median_views=None,
    )


FOOD = priced(1, "food_delivery", 12000.0, "Am comandat mic dejun din aplicație.")
PHONE = priced(2, "telecom", 9000.0)
DRINK = priced(3, "soft_drinks", 7000.0)


def production(conn: sqlite3.Connection, org: Organization) -> int:
    return create_production(
        conn,
        org.id,
        title="Weekend la mare",
        type="film",
        budget_eur=250000,
        entity_id=None,
        cast=[],
        raw_text=SCRIPT_A,
    )


def test_save_analysis_inserts_drafts(conn: sqlite3.Connection, org: Organization) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])

    slots = production_slots(conn, pid, "http://testserver/")
    assert [(s.scene_number, s.category, s.status) for s in slots] == [
        (1, "food_delivery", "draft"),
        (2, "telecom", "draft"),
    ]
    assert [s.value_eur for s in slots] == [12000.0, 9000.0]
    assert slots[0].scene_heading == SCENES_A[0].heading
    assert slots[0].source_lines == ["Am comandat mic dejun din aplicație."]
    assert slots[0].character == "TUDOR" and slots[0].fit_score == 8
    assert slots[0].production_title == "Weekend la mare"
    assert load_scenes(conn, pid) == SCENES_A


def test_reanalyze_keeps_reviewed_slots(conn: sqlite3.Connection, org: Organization) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    a, b = production_slots(conn, pid, "http://testserver/")
    conn.execute("UPDATE placement_slots SET status = 'approved' WHERE id = ?", (a.id,))
    conn.execute("UPDATE placement_slots SET status = 'rejected' WHERE id = ?", (b.id,))
    conn.commit()

    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE, DRINK])

    slots = production_slots(conn, pid, "http://testserver/")
    assert len(slots) == 3
    kept = [s for s in slots if (s.scene_number, s.category) == (1, "food_delivery")]
    assert [(s.id, s.status) for s in kept] == [(a.id, "approved")]
    phone = [s for s in slots if s.category == "telecom"]
    assert len(phone) == 1 and phone[0].status == "draft"  # B (rejected) was replaced
    assert b.status == "draft"  # read before the SQL update; the new row is a fresh draft
    assert [s.status for s in slots if s.category == "soft_drinks"] == ["draft"]


def test_save_analysis_leaves_other_productions(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    other = add_production(conn, org.id, "Film B")
    kept = add_slot(conn, other, "food_delivery", status="draft")
    conn.commit()
    save_analysis(conn, pid, SCENES_A, [FOOD])
    assert [s.id for s in production_slots(conn, other, "http://testserver/")] == [kept]


def test_load_scenes_empty_before_analyze(conn: sqlite3.Connection, org: Organization) -> None:
    assert load_scenes(conn, production(conn, org)) == []


def test_budget_recovery(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Film A")
    for status, value in (("approved", 12000), ("published", 8000), ("draft", 5000)):
        add_slot(conn, film, "x", status=status, value=value)
    internal = add_slot(conn, film, "x", status="approved", value=3000)
    conn.execute("UPDATE placement_slots SET is_internal = 1 WHERE id = ?", (internal,))
    conn.commit()
    slots = production_slots(conn, film, "http://testserver/")

    recovery = budget_recovery(100000, slots)
    assert recovery.budget_eur == 100000
    assert recovery.covered_eur == 20000.0
    assert recovery.approved_slots == 2
    assert recovery.percent == 20.0
    assert budget_recovery(0, slots).percent == 0.0
