"""A production's analysis in storage: its scenes and placement slots, reviewing a slot and
publishing the approved ones to the Vault. Slots have no `org_id`: every org check goes through
`productions.org_id`."""

import json
import math
import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from app.models.schemas import (
    BudgetRecovery,
    ProductionAnalysis,
    SceneAnalysis,
    Slot,
    SlotUpdate,
)
from app.services.internal_assets import InternalSlotDraft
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
    internal: Sequence[InternalSlotDraft] = (),
) -> None:
    """Saves the scenes, the priced spots and the org's own assets placed in scenes as `draft`
    slots, in one transaction. Draft and rejected slots of the production are replaced;
    reviewed slots are kept, and a spot in the same scene and category as a kept slot is
    skipped. An internal slot's category is its kind."""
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
        for draft in internal:
            if (draft.scene_number, draft.asset.kind) in kept:
                continue
            conn.execute(
                "INSERT INTO placement_slots (production_id, scene_number, scene_heading,"
                " category, fit_reason, value_eur, is_internal, internal_kind, status)"
                " VALUES (?, ?, ?, ?, ?, ?, 1, ?, 'draft')",
                (
                    production_id,
                    draft.scene_number,
                    draft.scene_heading,
                    draft.asset.kind,
                    draft.reason,
                    draft.value_eur,
                    draft.asset.kind,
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


def production_slots(conn: sqlite3.Connection, production_id: int, media_base: str) -> list[Slot]:
    """The production's slots, by scene number, then ID."""
    rows = conn.execute(
        f"{SLOT_SELECT} WHERE s.production_id = ? ORDER BY s.scene_number, s.id",
        (production_id,),
    ).fetchall()
    return [slot_from_row(row, media_base) for row in rows]


def budget_recovery(budget_eur: float, slots: list[Slot]) -> BudgetRecovery:
    """What the approved and sold non-internal slots cover of the budget."""
    covered = [s for s in slots if not s.is_internal and s.status in COVERED]
    total = round(sum(s.value_eur for s in covered), 2)
    percent = round(total / budget_eur * 100, 1) if budget_eur > 0 else 0.0
    return BudgetRecovery(
        budget_eur=budget_eur, covered_eur=total, approved_slots=len(covered), percent=percent
    )


def get_analysis(
    conn: sqlite3.Connection, org_id: int, production_id: int, media_base: str
) -> ProductionAnalysis | None:
    """The production with its saved scenes, slots and budget recovery; None when it is
    unknown or belongs to another organization. The org's own assets placed in scenes are in
    `internal_slots`, never in `slots`."""
    production = get_production(conn, org_id, production_id)
    if production is None:
        return None
    every = production_slots(conn, production_id, media_base)
    slots = [s for s in every if not s.is_internal]
    return ProductionAnalysis(
        production=production,
        scenes=load_scenes(conn, production_id),
        slots=slots,
        internal_slots=[s for s in every if s.is_internal],
        budget_recovery=budget_recovery(production.budget_eur, slots),
    )


class SlotConflict(Exception):
    """The slot's status does not allow the change (409)."""


class SlotInvalid(Exception):
    """The update itself is not valid (422)."""


def _slot_row(conn: sqlite3.Connection, org_id: int, slot_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        f"{SLOT_SELECT} WHERE s.id = ? AND p.org_id = ?", (slot_id, org_id)
    ).fetchone()
    return row


def get_slot(conn: sqlite3.Connection, org_id: int, slot_id: int, media_base: str) -> Slot | None:
    """The organization's slot; None when it is unknown or belongs to another organization."""
    row = _slot_row(conn, org_id, slot_id)
    return slot_from_row(row, media_base) if row else None


def update_slot(
    conn: sqlite3.Connection, org_id: int, slot_id: int, update: SlotUpdate, media_base: str
) -> Slot | None:
    """Approves, rejects or reprices a slot in review (draft, approved or rejected). None when
    the slot is not the organization's. `SlotInvalid` for an empty update or a price that is
    not a positive finite number; `SlotConflict` for a slot out of review or for approving an
    unsafe slot. A price is rounded to cents."""
    if update.status is None and update.value_eur is None:
        raise SlotInvalid("Send a status, a value_eur or both")
    value = update.value_eur
    if value is not None:
        if not math.isfinite(value) or value <= 0:
            raise SlotInvalid("value_eur must be a positive number")
        value = round(value, 2)
    slot = get_slot(conn, org_id, slot_id, media_base)
    if slot is None:
        return None
    if slot.status not in REVIEWABLE:
        raise SlotConflict(f"A {slot.status} slot can no longer be reviewed")
    if update.status == "approved" and slot.safety_flag:
        raise SlotConflict("Unsafe slots can't be approved")
    with conn:
        conn.execute(
            "UPDATE placement_slots SET status = COALESCE(?, status),"
            " value_eur = COALESCE(?, value_eur) WHERE id = ? AND status IN (?, ?, ?)",
            (update.status, value, slot_id, *REVIEWABLE),
        )
    return get_slot(conn, org_id, slot_id, media_base)


def publish_production(
    conn: sqlite3.Connection, org_id: int, production_id: int
) -> list[int] | None:
    """Publishes the production's approved, safe slots to the Vault and returns their IDs,
    sorted; a second call returns `[]`. Internal slots are never published. None when the
    production is not the organization's."""
    if not conn.execute(
        "SELECT 1 FROM productions WHERE id = ? AND org_id = ?", (production_id, org_id)
    ).fetchone():
        return None
    with conn:
        ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM placement_slots WHERE production_id = ?"
                " AND status = 'approved' AND safety_flag = 0 AND is_internal = 0 ORDER BY id",
                (production_id,),
            )
        ]
        conn.executemany(
            "UPDATE placement_slots SET status = 'published' WHERE id = ? AND status = 'approved'",
            [(i,) for i in ids],
        )
    return ids
