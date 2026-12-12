"""A production's analysis in storage: its scenes and placement slots, reviewing a slot and
publishing the approved ones to the Vault. Slots have no `org_id`: every org check goes through
`productions.org_id`."""

import json
import math
import sqlite3
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from app.models.schemas import (
    BlockedBrand,
    BudgetRecovery,
    CharacterSlots,
    ProductionAnalysis,
    SceneAnalysis,
    Slot,
    SlotUpdate,
    SuggestedBrand,
)
from app.services import holds
from app.services.internal_assets import InternalSlotDraft
from app.services.pricing import budget_recovery_totals
from app.services.productions import cast_suggestions, get_production, production_row
from app.services.vault import SLOT_SELECT, slot_from_row, slots_from_rows

if TYPE_CHECKING:
    from app.graphs.production import PricedOpportunity

_SCENES = TypeAdapter(list[SceneAnalysis])
_SUGGESTED = TypeAdapter(list[SuggestedBrand])
_BLOCKED = TypeAdapter(list[BlockedBrand])

# Statuses a human set or that sales holds: a new analysis never replaces them.
REVIEWED = ("approved", "published", "reserved", "sold")
# Statuses that count toward the budget recovery.
COVERED = REVIEWED
# Statuses the review (approve, reject, reprice) can change.
REVIEWABLE = ("draft", "approved", "rejected")
SPOT_GONE = "The cast or type changed and this spot was not found again: review it before approving"


def save_analysis(
    conn: sqlite3.Connection,
    production_id: int,
    scenes: list[SceneAnalysis],
    priced: "list[PricedOpportunity]",
    failed_scenes: Collection[int] = (),
    internal: Sequence[InternalSlotDraft] | None = None,
    *,
    refresh_approved: bool = False,
) -> None:
    """Saves the scenes and the priced spots as slots, with their blocked and suggested
    brands and their rewrite (#26), in one transaction.

    A draft or rejected slot whose spot (scene and category) comes back is updated in place:
    it keeps its ID and status, and a rejection and a price set by hand survive. A draft or
    rejected slot whose spot is gone is deleted. A reviewed slot is kept, and a new spot in
    the same scene and category is skipped; if its scene is now unsafe, the slot is flagged
    and an approved one goes back to draft, so it can't be published. The scenes in
    `failed_scenes` (their batch failed) keep their earlier verdict and slots. New slots get
    IDs above every ID handed out before.

    `internal` are the org's own assets placed in scenes (#27), saved as internal slots by
    the same rules, keyed by scene and kind (their category is the kind), with the key of the
    asset they place (`asset_key`, #138). With `None` (the
    placement did not run) the production's internal slots are left as they are.

    With `refresh_approved` (a cast or type change, #116) an approved sponsor slot is updated
    in place like a draft, and goes back to draft when its price, its sponsors, its blocked
    brands or its safety changed; one whose spot no longer comes back goes back to draft with a
    note in `fit_reason` and keeps its price set by hand.
    Published, reserved and sold slots are never touched."""
    failed = set(failed_scenes)
    headings = {s.scene_number: s.heading for s in scenes}
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")  # one analysis at a time, as publish does
        previous = {s.scene_number: s for s in load_scenes(conn, production_id)}
        saved = [previous.get(s.scene_number, s) if s.scene_number in failed else s for s in scenes]
        conn.execute(
            "UPDATE productions SET scenes_json = ? WHERE id = ?",
            (_SCENES.dump_json(saved).decode("utf-8"), production_id),
        )
        unsafe = {s.scene_number: s for s in saved if s.safety_flag}
        floor = conn.execute("SELECT last_id FROM slot_id_floor WHERE id = 1").fetchone()
        top = max(
            floor["last_id"] if floor else 0,
            conn.execute("SELECT COALESCE(MAX(id), 0) FROM placement_slots").fetchone()[0],
        )
        reviewed: set[tuple[int, str]] = set()
        open_rows: dict[tuple[int, str], sqlite3.Row] = {}
        candidates: set[int] = set()  # draft and rejected slots outside the failed scenes
        for row in conn.execute(
            "SELECT id, scene_number, category, status, price_edited, is_internal, value_eur,"
            " suggested_brands_json, blocked_brands_json"
            " FROM placement_slots WHERE production_id = ? ORDER BY id",
            (production_id,),
        ):
            key = (row["scene_number"], row["category"])
            if row["status"] in REVIEWED:
                scene = unsafe.get(row["scene_number"])
                if scene is not None and row["scene_number"] not in failed:
                    conn.execute(
                        "UPDATE placement_slots SET safety_flag = 1, safety_reason = ?,"
                        " status = CASE WHEN status = 'approved' THEN 'draft' ELSE status END"
                        " WHERE id = ?",
                        (scene.safety_reason, row["id"]),
                    )
                elif (
                    refresh_approved
                    and row["status"] == "approved"
                    and not row["is_internal"]
                    and row["scene_number"] not in failed
                ):
                    # A cast or type change: updated in place below, never deleted.
                    open_rows.setdefault(key, row)
                    continue
                reviewed.add(key)
            elif row["scene_number"] not in failed:
                if internal is None and row["is_internal"]:
                    # No placement answer: an internal draft is kept, unless its scene has
                    # become unsafe, where it is deleted like any other unused draft.
                    if row["scene_number"] in unsafe:
                        candidates.add(row["id"])
                    continue
                open_rows.setdefault(key, row)
                candidates.add(row["id"])
        used: set[int] = set()
        for item in priced:
            spot = item.opportunity
            key = (spot.scene_number, spot.category)
            if key in reviewed or spot.scene_number in failed:
                continue
            fields = (
                headings.get(spot.scene_number, ""),
                spot.integration_level,
                spot.character,
                spot.fit_score,
                spot.fit_reason,
                int(spot.safety_flag),
                spot.safety_reason,
                json.dumps(spot.source_lines, ensure_ascii=False),
                _SUGGESTED.dump_json(item.suggested_brands).decode("utf-8"),
                _BLOCKED.dump_json(item.blocked_brands).decode("utf-8"),
                item.rewrite.model_dump_json() if item.rewrite else None,
            )
            row = open_rows.pop(key, None)
            if row is not None:
                used.add(row["id"])
                value = row["value_eur"] if row["price_edited"] else item.value_eur
                # An approved slot whose price or sponsors changed goes back for a new look.
                back_to_draft = row["status"] == "approved" and (
                    value != row["value_eur"]
                    or bool(fields[5])  # a risky spot can't stay approved
                    or fields[8] != row["suggested_brands_json"]
                    or fields[9] != row["blocked_brands_json"]
                )
                conn.execute(
                    "UPDATE placement_slots SET scene_heading = ?, integration_level = ?,"
                    " character = ?, fit_score = ?, fit_reason = ?, safety_flag = ?,"
                    " safety_reason = ?, source_lines_json = ?, suggested_brands_json = ?,"
                    " blocked_brands_json = ?, rewrites_json = ?, value_eur = ?,"
                    " status = CASE WHEN ? THEN 'draft' ELSE status END"
                    " WHERE id = ?",
                    (*fields, value, int(back_to_draft), row["id"]),
                )
                continue
            top += 1
            conn.execute(
                "INSERT INTO placement_slots (id, production_id, scene_number, scene_heading,"
                " integration_level, character, fit_score, fit_reason, safety_flag,"
                " safety_reason, source_lines_json, suggested_brands_json, blocked_brands_json,"
                " rewrites_json, category, value_eur, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
                (top, production_id, spot.scene_number, *fields, spot.category, item.value_eur),
            )
        for draft in internal or ():
            key = (draft.scene_number, draft.asset.kind)
            if key in reviewed or draft.scene_number in failed:
                continue
            row = open_rows.pop(key, None)
            if row is not None:
                used.add(row["id"])
                conn.execute(
                    "UPDATE placement_slots SET scene_heading = ?, fit_reason = ?,"
                    " is_internal = 1, internal_kind = ?, asset_key = ?,"
                    " value_eur = CASE WHEN price_edited = 1 THEN value_eur ELSE ? END"
                    " WHERE id = ?",
                    (
                        draft.scene_heading,
                        draft.reason,
                        draft.asset.kind,
                        draft.asset.key,
                        draft.value_eur,
                        row["id"],
                    ),
                )
                continue
            top += 1
            conn.execute(
                "INSERT INTO placement_slots (id, production_id, scene_number, scene_heading,"
                " category, fit_reason, value_eur, is_internal, internal_kind, asset_key, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'draft')",
                (
                    top,
                    production_id,
                    draft.scene_number,
                    draft.scene_heading,
                    draft.asset.kind,
                    draft.reason,
                    draft.value_eur,
                    draft.asset.kind,
                    draft.asset.key,
                ),
            )
        # An approved slot whose spot did not come back (refresh_approved) can't stay
        # approved at its old price: back to draft with a note. A price set by hand and the
        # rejections stay; draft slots whose spot is gone are deleted below.
        conn.executemany(
            "UPDATE placement_slots SET status = 'draft', fit_reason = ? WHERE id = ?",
            [
                (SPOT_GONE, row["id"])
                for row in open_rows.values()
                if row["status"] == "approved" and row["id"] not in used
            ],
        )
        conn.executemany(
            "DELETE FROM placement_slots WHERE id = ?",
            [(i,) for i in sorted(candidates - used)],
        )
        conn.execute(
            "INSERT INTO slot_id_floor (id, last_id) VALUES (1, ?)"
            " ON CONFLICT (id) DO UPDATE SET last_id = excluded.last_id",
            (top,),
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
    return slots_from_rows(rows, "production_slots", media_base)


def budget_recovery(budget_eur: float | None, slots: list[Slot]) -> BudgetRecovery:
    """What the approved and sold non-internal slots cover of the budget. With no budget the
    percent is None; the covered total and the count are still given."""
    covered = [s for s in slots if not s.is_internal and s.status in COVERED]
    total, percent = budget_recovery_totals(budget_eur or 0, (s.value_eur for s in covered))
    return BudgetRecovery(
        budget_eur=budget_eur,
        covered_eur=total,
        approved_slots=len(covered),
        percent=percent if budget_eur else None,
    )


def slot_characters(slots: list[Slot]) -> list[CharacterSlots]:
    """The characters of the sponsor slots with how many slots each has: most slots first,
    then by name. Internal slots and slots with no character are not counted."""
    counts: dict[str, int] = {}
    for slot in slots:
        if slot.is_internal or not slot.character:
            continue
        counts[slot.character] = counts.get(slot.character, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [CharacterSlots(name=name, slots=count) for name, count in ranked]


def get_analysis(
    conn: sqlite3.Connection, org_id: int, production_id: int, media_base: str
) -> ProductionAnalysis | None:
    """The production with its saved scenes, slots, budget recovery, the characters of its
    slots and the roster creators the script names; None when it is unknown or belongs to
    another organization. The org's own assets placed in scenes are in `internal_slots`,
    never in `slots`."""
    row = production_row(conn, org_id, production_id)
    production = get_production(conn, org_id, production_id)
    if row is None or production is None:
        return None
    every = production_slots(conn, production_id, media_base)
    slots = [s for s in every if not s.is_internal]
    characters = slot_characters(slots)
    return ProductionAnalysis(
        production=production,
        scenes=load_scenes(conn, production_id),
        slots=slots,
        internal_slots=[s for s in every if s.is_internal],
        budget_recovery=budget_recovery(production.budget_eur, slots),
        characters=characters,
        cast_suggestions=cast_suggestions(conn, org_id, row, [c.name for c in characters]),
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


def slot_production_id(conn: sqlite3.Connection, org_id: int, slot_id: int) -> int | None:
    """The production of the organization's slot; None when it is not the organization's."""
    row = conn.execute(
        "SELECT s.production_id FROM placement_slots s JOIN productions p"
        " ON p.id = s.production_id WHERE s.id = ? AND p.org_id = ?",
        (slot_id, org_id),
    ).fetchone()
    return int(row["production_id"]) if row else None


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
        if not math.isfinite(value) or round(value, 2) <= 0:
            raise SlotInvalid("value_eur must be at least 0.01")
        value = round(value, 2)
    slot = get_slot(conn, org_id, slot_id, media_base)
    if slot is None:
        return None
    if slot.status not in REVIEWABLE:
        raise SlotConflict(f"A {slot.status} slot can no longer be reviewed")
    if update.status == "approved" and slot.safety_flag:
        raise SlotConflict("Unsafe slots can't be approved")
    with conn:
        changed = conn.execute(
            "UPDATE placement_slots SET status = COALESCE(?, status),"
            " value_eur = COALESCE(?, value_eur),"
            " price_edited = CASE WHEN ? IS NULL THEN price_edited ELSE 1 END"
            " WHERE id = ? AND status IN (?, ?, ?)"
            " AND NOT (COALESCE(?, '') = 'approved' AND safety_flag = 1)",
            (update.status, value, value, slot_id, *REVIEWABLE, update.status),
        ).rowcount
    if changed == 0:
        raise SlotConflict("The slot changed while it was being reviewed: reload it")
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
        if not conn.in_transaction:
            # Take the write lock before reading: two publishes run one after the other, and
            # the second finds nothing left to publish.
            conn.execute("BEGIN IMMEDIATE")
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
        # A slot that a Sent or Won deal already lists is held as soon as it is back (#136).
        holds.sync_slot_statuses(conn, org_id)
    return ids
