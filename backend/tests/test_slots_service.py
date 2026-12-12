"""Saving an analysis: scenes and draft slots, keeping slots a human reviewed (#25, Task 2)."""

import sqlite3
import threading
from pathlib import Path

import pytest

from app.graphs.production import PricedOpportunity
from app.models.db import connect
from app.models.schemas import Organization, SceneAnalysis, SceneOpportunity, Slot, SlotUpdate
from app.services.internal_assets import AssetEntry, InternalSlotDraft
from app.services.productions import create_production
from app.services.scenes import split_by_headings
from app.services.slots import (
    SlotConflict,
    SlotInvalid,
    budget_recovery,
    get_analysis,
    get_slot,
    load_scenes,
    production_slots,
    publish_production,
    save_analysis,
    update_slot,
)
from app.services.vault import list_vault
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


def test_reanalyze_keeps_reviewed_and_rejected_slots(
    conn: sqlite3.Connection, org: Organization
) -> None:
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
    assert [(s.id, s.status) for s in phone] == [(b.id, "rejected")]  # S3: the rejection stays
    assert [s.status for s in slots if s.category == "soft_drinks"] == ["draft"]


def test_reanalyze_keeps_manual_price_and_updates_the_rest(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    food, phone = production_slots(conn, pid, "http://testserver/")
    update_slot(conn, org.id, food.id, SlotUpdate(value_eur=5000), "http://testserver/")

    save_analysis(
        conn, pid, SCENES_A, [priced(1, "food_delivery", 99.0), priced(2, "telecom", 77.0)]
    )

    after = {s.category: s for s in production_slots(conn, pid, "http://testserver/")}
    assert (after["food_delivery"].id, after["food_delivery"].value_eur) == (food.id, 5000.0)
    assert (after["telecom"].id, after["telecom"].value_eur) == (phone.id, 77.0)


def test_reanalyze_drops_draft_whose_spot_is_gone(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    save_analysis(conn, pid, SCENES_A, [FOOD])
    assert [s.category for s in production_slots(conn, pid, "http://testserver/")] == [
        "food_delivery"
    ]


def test_reanalyze_never_reissues_a_slot_id(conn: sqlite3.Connection, org: Organization) -> None:
    """I4: the top draft is deleted and a new spot appears: the new slot gets a new ID."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    _, phone = production_slots(conn, pid, "http://testserver/")

    save_analysis(conn, pid, SCENES_A, [FOOD])  # phone (the highest ID) is deleted
    save_analysis(conn, pid, SCENES_A, [FOOD, DRINK])

    ids = {s.category: s.id for s in production_slots(conn, pid, "http://testserver/")}
    assert ids["soft_drinks"] > phone.id


def test_reanalyze_unsafe_scene_blocks_an_approved_slot(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I1: scene 2 turns unsafe: its approved slot is flagged and can't be published."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    food, phone = production_slots(conn, pid, "http://testserver/")
    update_slot(conn, org.id, phone.id, SlotUpdate(status="approved"), "http://testserver/")
    update_slot(conn, org.id, food.id, SlotUpdate(status="approved"), "http://testserver/")
    scenes = [
        s.model_copy(update={"safety_flag": True, "safety_reason": "Alcohol"})
        if s.scene_number == 2
        else s
        for s in SCENES_A
    ]

    save_analysis(conn, pid, scenes, [FOOD])

    after = {s.category: s for s in production_slots(conn, pid, "http://testserver/")}
    assert (after["telecom"].safety_flag, after["telecom"].safety_reason) == (True, "Alcohol")
    assert after["telecom"].status == "draft"
    assert publish_production(conn, org.id, pid) == [food.id]
    with pytest.raises(SlotConflict):
        update_slot(conn, org.id, phone.id, SlotUpdate(status="approved"), "http://testserver/")


def test_reanalyze_unsafe_scene_flags_a_published_slot(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [PHONE])
    (phone,) = production_slots(conn, pid, "http://testserver/")
    update_slot(conn, org.id, phone.id, SlotUpdate(status="approved"), "http://testserver/")
    publish_production(conn, org.id, pid)
    scenes = [
        s.model_copy(update={"safety_flag": True}) if s.scene_number == 2 else s for s in SCENES_A
    ]

    save_analysis(conn, pid, scenes, [])

    (after,) = production_slots(conn, pid, "http://testserver/")
    assert (after.status, after.safety_flag) == ("published", True)  # Tier 2 skips flagged slots


def test_reanalyze_failed_scenes_keep_their_drafts_and_verdict(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I3: scene 2's batch failed: its draft and its old verdict stay; scene 1 is refreshed."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    failed_scene = SCENES_A[1].model_copy(
        update={"safety_flag": True, "safety_reason": "Not checked: the safety check failed"}
    )
    scenes = [failed_scene if s.scene_number == 2 else s for s in SCENES_A]

    save_analysis(conn, pid, scenes, [priced(1, "food_delivery", 1.0)], failed_scenes=(2,))

    after = {s.category: s for s in production_slots(conn, pid, "http://testserver/")}
    assert after["telecom"].value_eur == 9000.0 and not after["telecom"].safety_flag
    assert after["food_delivery"].value_eur == 1.0
    assert load_scenes(conn, pid)[1] == SCENES_A[1]  # the earlier verdict, not the fail-closed one


def test_save_analysis_first_time_with_failed_scene_uses_failclosed_verdict(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    failed_scene = SCENES_A[1].model_copy(update={"safety_flag": True})
    scenes = [failed_scene if s.scene_number == 2 else s for s in SCENES_A]
    save_analysis(conn, pid, scenes, [], failed_scenes=(2,))
    assert load_scenes(conn, pid)[1].safety_flag is True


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
    no_budget = budget_recovery(None, slots)  # #116: the budget is optional
    assert (no_budget.budget_eur, no_budget.percent) == (None, None)
    assert (no_budget.covered_eur, no_budget.approved_slots) == (20000.0, 2)


def test_publish_runs_after_a_concurrent_review_commits(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I2: a publish waits for the writer in flight and then sees its change."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    food, phone = production_slots(conn, pid, "http://testserver/")
    for slot in (food, phone):
        update_slot(conn, org.id, slot.id, SlotUpdate(status="approved"), "http://testserver/")

    other = connect()
    results: list[list[int] | None] = []
    try:
        other.execute("BEGIN IMMEDIATE")  # another request holds the write lock
        thread = threading.Thread(
            target=lambda: results.append(publish_production(conn, org.id, pid))
        )
        thread.start()
        thread.join(0.3)
        assert thread.is_alive()  # the publish is waiting, not reading stale rows
        other.execute("UPDATE placement_slots SET status = 'rejected' WHERE id = ?", (phone.id,))
        other.commit()
        thread.join(10)
    finally:
        other.close()
    assert results == [[food.id]]


def test_update_slot_rejects_price_that_rounds_to_zero(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD])
    (food,) = production_slots(conn, pid, "http://testserver/")
    with pytest.raises(SlotInvalid):
        update_slot(conn, org.id, food.id, SlotUpdate(value_eur=0.004), "http://testserver/")
    assert production_slots(conn, pid, "http://testserver/")[0].value_eur == 12000.0


def test_update_slot_conflicts_when_nothing_was_saved(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S1: the slot is published between the read and the guarded UPDATE."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD])
    (food,) = production_slots(conn, pid, "http://testserver/")
    real = get_slot

    def stale(c: sqlite3.Connection, org_id: int, slot_id: int, media_base: str) -> Slot | None:
        slot = real(c, org_id, slot_id, media_base)
        c.execute("UPDATE placement_slots SET status = 'published' WHERE id = ?", (slot_id,))
        c.commit()
        return slot

    monkeypatch.setattr("app.services.slots.get_slot", stale)
    with pytest.raises(SlotConflict):
        update_slot(conn, org.id, food.id, SlotUpdate(status="rejected"), "http://testserver/")


def test_production_slots_skips_a_malformed_row(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """S4"""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE])
    conn.execute(
        "UPDATE placement_slots SET suggested_brands_json = 'not json' WHERE category = 'telecom'"
    )
    conn.commit()
    assert [s.category for s in production_slots(conn, pid, "http://testserver/")] == [
        "food_delivery"
    ]
    assert get_analysis(conn, org.id, pid, "http://testserver/") is not None
    assert [
        s.category
        for s in list_vault(conn, org.id, status="draft", media_base="http://testserver/")
    ] == ["food_delivery"]


def test_failed_placement_deletes_internal_draft_in_unsafe_scene(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = production(conn, org)
    safe = [s.model_copy(update={"safety_flag": False, "safety_reason": None}) for s in SCENES_A]
    asset = AssetEntry(
        id="a", kind="owned_event", name="Fest", description="d", base_price_eur=1000
    )
    drafts = [
        InternalSlotDraft(3, safe[2].heading, asset, "Fits.", 500.0),
        InternalSlotDraft(
            6, safe[5].heading, asset.model_copy(update={"kind": "music_sync"}), "Fits.", 500.0
        ),
    ]
    save_analysis(conn, pid, safe, [priced(1, "food_delivery", 100)], (), drafts)
    assert sorted(s.scene_number for s in production_slots(conn, pid, "") if s.is_internal) == [
        3,
        6,
    ]
    unsafe = [
        s.model_copy(update={"safety_flag": True, "safety_reason": "Alcohol"})
        if s.scene_number == 3
        else s
        for s in safe
    ]
    save_analysis(conn, pid, unsafe, [priced(1, "food_delivery", 100)], (), None)
    kept = [s.scene_number for s in production_slots(conn, pid, "") if s.is_internal]
    assert kept == [
        6
    ]  # the placement call failed: the safe scene's draft stays, the unsafe one goes
