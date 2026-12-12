"""A production's analysis in storage: its scenes and placement slots, reviewing a slot and
publishing the approved ones to the Vault. Slots have no `org_id`: every org check goes through
`productions.org_id`."""

import json
import sqlite3
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from app.models.schemas import (
    BudgetRecovery,
    ProductionAnalysis,
    SceneAnalysis,
    Slot,
)
from app.services.productions import get_production
from app.services.vault import SLOT_SELECT, slot_from_row

if TYPE_CHECKING:
    from app.graphs.production import PricedOpportunity

_SCENES = TypeAdapter(list[SceneAnalysis])

# Statuses a human set or that sales holds: a new analysis never replaces them.
REVIEWED = ("approved", "published", "reserved", "sold")
# Statuses that count toward the budget recovery.
COVERED = REVIEWED
# Statuses the review (approve, reject, reprice) can change.
REVIEWABLE = ("draft", "approved", "rejected")


def save_analysis(
    conn: sqlite3.Connection,
    production_id: int,
    scenes: list[SceneAnalysis],
    priced: "list[PricedOpportunity]",
) -> None:
    """Saves the scenes and the priced spots as `draft` slots, in one transaction. Draft and
    rejected slots of the production are replaced; reviewed slots are kept, and a spot in the
    same scene and category as a kept slot is skipped."""
    headings = {s.scene_number: s.heading for s in scenes}
    with conn:
        conn.execute(
            "UPDATE productions SET scenes_json = ? WHERE id = ?",
            (_SCENES.dump_json(scenes).decode("utf-8"), production_id),
        )
        conn.execute(
            "DELETE FROM placement_slots WHERE production_id = ?"
            " AND status IN ('draft', 'rejected')",
            (production_id,),
        )
        kept = {
            (row["scene_number"], row["category"])
            for row in conn.execute(
                "SELECT scene_number, category FROM placement_slots WHERE production_id = ?",
                (production_id,),
            )
        }
        for item in priced:
            spot = item.opportunity
            if (spot.scene_number, spot.category) in kept:
                continue
            conn.execute(
                "INSERT INTO placement_slots (production_id, scene_number, scene_heading,"
                " category, integration_level, character, fit_score, fit_reason, safety_flag,"
                " safety_reason, value_eur, source_lines_json, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
                (
                    production_id,
                    spot.scene_number,
                    headings.get(spot.scene_number, ""),
                    spot.category,
                    spot.integration_level,
                    spot.character,
                    spot.fit_score,
                    spot.fit_reason,
                    int(spot.safety_flag),
                    spot.safety_reason,
                    item.value_eur,
                    json.dumps(spot.source_lines, ensure_ascii=False),
                ),
            )


def load_scenes(conn: sqlite3.Connection, production_id: int) -> list[SceneAnalysis]:
    """The saved scenes; `[]` before the first analysis."""
    row = conn.execute(
        "SELECT scenes_json FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    if row is None or row["scenes_json"] is None:
        return []
    return _SCENES.validate_json(row["scenes_json"])


def production_slots(conn: sqlite3.Connection, production_id: int) -> list[Slot]:
    """The production's slots, by scene number, then ID."""
    rows = conn.execute(
        f"{SLOT_SELECT} WHERE s.production_id = ? ORDER BY s.scene_number, s.id",
        (production_id,),
    ).fetchall()
    return [slot_from_row(row) for row in rows]


def budget_recovery(budget_eur: float, slots: list[Slot]) -> BudgetRecovery:
    """What the approved and sold non-internal slots cover of the budget."""
    covered = [s for s in slots if not s.is_internal and s.status in COVERED]
    total = round(sum(s.value_eur for s in covered), 2)
    percent = round(total / budget_eur * 100, 1) if budget_eur > 0 else 0.0
    return BudgetRecovery(
        budget_eur=budget_eur, covered_eur=total, approved_slots=len(covered), percent=percent
    )


def get_analysis(
    conn: sqlite3.Connection, org_id: int, production_id: int
) -> ProductionAnalysis | None:
    """The production with its saved scenes, slots and budget recovery; None when it is
    unknown or belongs to another organization. Internal slots come with #27."""
    production = get_production(conn, org_id, production_id)
    if production is None:
        return None
    slots = production_slots(conn, production_id)
    return ProductionAnalysis(
        production=production,
        scenes=load_scenes(conn, production_id),
        slots=slots,
        internal_slots=[],
        budget_recovery=budget_recovery(production.budget_eur, slots),
    )
