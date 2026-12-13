"""Which deals hold which Vault slots (#136). Nothing is stored per hold: a slot's deals are
read from the Tier 2 of the organization's saved offers, and a deal's status decides the hold.
Sent reserves the slot, Won sells it, and a release in the Vault (`slot_releases`) ends one
deal's hold while the deal keeps its status.

`sync_slot_statuses` writes the result into `placement_slots.status`, so `query_vault` and the
script-removal guard keep reading the stored status. This module reads `offers` by SQL and
never imports `services.offers`, which calls it."""

import logging
import sqlite3
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ValidationError

from app.models.schemas import DealRef, OfferSlotState, OfferStatus, SlotHold, SlotStatus
from app.services.vault import INVENTORY

logger = logging.getLogger(__name__)

# The deal statuses that hold a slot.
HOLDING: tuple[OfferStatus, ...] = ("sent", "won")


class _SlotRef(BaseModel):
    id: int


class _AssetRef(BaseModel):
    id: str


class _Tier2(BaseModel):
    """The parts of a saved Tier 2 this module needs; the rest of the JSON is ignored."""

    slots: list[_SlotRef] = []
    internal_assets: list[_AssetRef] = []


@dataclass(frozen=True)
class Deal:
    """One saved offer, as the Vault sees it. `status_at` is the time it last became a live
    candidate for a slot: its last status change or restore (ISO text), or its creation time
    when neither happened. `restored` says that the last of those was a restore. `declined` is
    the slots a client accept ("Creators only") left out: they stay off the deal after an archive
    and a restore, because the answer is saved with the deal (#131)."""

    offer_id: int
    brand: str
    status: OfferStatus
    created_at: datetime
    archived: bool
    slot_ids: tuple[int, ...]
    asset_keys: tuple[str, ...]
    status_at: str
    restored: bool = False
    declined: frozenset[int] = frozenset()


class _Answer(BaseModel):
    """The parts of a saved client answer this module needs."""

    kind: str
    declined_slot_ids: list[int] = []


def _declined(offer_id: int, raw: str | None) -> frozenset[int]:
    """The slots the client's accept declined; none for no answer or one that cannot be read."""
    if not raw:
        return frozenset()
    try:
        answer = _Answer.model_validate_json(raw)
    except ValidationError as error:
        logger.warning("holds: offer %s has an answer that cannot be read: %s", offer_id, error)
        return frozenset()
    return frozenset(answer.declined_slot_ids) if answer.kind == "accepted" else frozenset()


def _tier2(offer_id: int, raw: str | None) -> _Tier2:
    if not raw:
        return _Tier2()
    try:
        return _Tier2.model_validate_json(raw)
    except ValidationError as error:
        logger.warning("holds: offer %s has a Tier 2 that cannot be read: %s", offer_id, error)
        return _Tier2()


def org_deals(conn: sqlite3.Connection, org_id: int) -> list[Deal]:
    """The organization's offers, newest first, archived ones included. An offer whose Tier 2
    cannot be read lists no slot and no asset."""
    rows = conn.execute(
        "SELECT o.id, o.brand, o.status, o.created_at, o.archived_at, o.tier2_json,"
        " o.answer_json,"
        " (SELECT e.at FROM offer_events e WHERE e.offer_id = o.id"
        "  AND e.kind IN ('status', 'restored') ORDER BY e.id DESC LIMIT 1) AS status_at,"
        " (SELECT e.kind FROM offer_events e WHERE e.offer_id = o.id"
        "  AND e.kind IN ('status', 'restored') ORDER BY e.id DESC LIMIT 1) AS last_kind"
        " FROM offers o WHERE o.org_id = ? ORDER BY o.id DESC",
        (org_id,),
    ).fetchall()
    deals: list[Deal] = []
    for row in rows:
        tier2 = _tier2(row["id"], row["tier2_json"])
        deals.append(
            Deal(
                offer_id=row["id"],
                brand=row["brand"],
                status=row["status"],
                created_at=datetime.fromisoformat(row["created_at"]),
                archived=row["archived_at"] is not None,
                slot_ids=tuple(dict.fromkeys(s.id for s in tier2.slots)),
                asset_keys=tuple(dict.fromkeys(a.id for a in tier2.internal_assets)),
                status_at=row["status_at"] or row["created_at"],
                restored=row["last_kind"] == "restored",
                declined=_declined(row["id"], row["answer_json"]),
            )
        )
    return deals


def released_pairs(conn: sqlite3.Connection, org_id: int) -> set[tuple[int, int]]:
    """The (slot_id, offer_id) pairs released in the Vault, for the organization's offers."""
    rows = conn.execute(
        "SELECT r.slot_id, r.offer_id FROM slot_releases r JOIN offers o ON o.id = r.offer_id"
        " WHERE o.org_id = ?",
        (org_id,),
    )
    return {(row["slot_id"], row["offer_id"]) for row in rows}


def _ref(deal: Deal, hold: SlotHold, released: bool) -> DealRef:
    return DealRef(
        offer_id=deal.offer_id,
        brand=deal.brand,
        status=deal.status,
        created_at=deal.created_at,
        hold=hold,
        released=released,
    )


def _off(deal: Deal, slot_id: int, released: AbstractSet[tuple[int, int]]) -> bool:
    """The deal does not hold the slot: released in the Vault or declined by a client accept."""
    return (slot_id, deal.offer_id) in released or slot_id in deal.declined


def slot_deals(
    deals: Sequence[Deal], released: AbstractSet[tuple[int, int]]
) -> dict[int, list[DealRef]]:
    """For each slot, the live deals that list it, in the order of `deals`. Archived deals are
    left out. A Sent or Won deal that was not released is a candidate. With a Won candidate
    the slot is sold to the one whose status changed first (then the lowest offer id) and no
    other deal holds it; otherwise every Sent candidate reserves it. A Won deal that was
    restored from the archive is only a buyer when no other candidate has held the slot since
    before its restore: it never takes a slot from a deal that got it while it was archived,
    and shows hold "none" instead."""
    by_slot: dict[int, list[Deal]] = {}
    for deal in deals:
        if deal.archived:
            continue
        for slot_id in deal.slot_ids:
            by_slot.setdefault(slot_id, []).append(deal)
    result: dict[int, list[DealRef]] = {}
    for slot_id, listed in by_slot.items():
        candidates = {
            d.offer_id: d for d in listed if d.status in HOLDING and not _off(d, slot_id, released)
        }
        won = [
            d
            for d in candidates.values()
            if d.status == "won"
            and not (
                d.restored
                and any(
                    o.offer_id != d.offer_id and o.status_at < d.status_at
                    for o in candidates.values()
                )
            )
        ]
        buyer = min(won, key=lambda d: (d.status_at, d.offer_id)).offer_id if won else None
        guarded = {d.offer_id for d in candidates.values() if d.status == "won"} - {
            d.offer_id for d in won
        }
        refs: list[DealRef] = []
        for deal in listed:
            hold: SlotHold = "none"
            if buyer is not None:
                if deal.offer_id == buyer:
                    hold = "sold"
            elif deal.offer_id in candidates and deal.offer_id not in guarded:
                hold = "reserved"
            was_released = deal.status in HOLDING and _off(deal, slot_id, released)
            refs.append(_ref(deal, hold, was_released))
        result[slot_id] = refs
    return result


def asset_deals(deals: Sequence[Deal]) -> dict[str, list[DealRef]]:
    """For each own asset key, the live deals that list it, in the order of `deals`. An asset
    is not exclusive, so no deal holds it."""
    result: dict[str, list[DealRef]] = {}
    for deal in deals:
        if deal.archived:
            continue
        for key in deal.asset_keys:
            result.setdefault(key, []).append(_ref(deal, "none", False))
    return result


def held_status(refs: Sequence[DealRef]) -> SlotStatus:
    """The status an inventory slot has with these deals."""
    if any(ref.hold == "sold" for ref in refs):
        return "sold"
    if any(ref.hold == "reserved" for ref in refs):
        return "reserved"
    return "published"


def offer_slot_states(
    conn: sqlite3.Connection, org_id: int, offer_id: int, slot_ids: Sequence[int]
) -> dict[int, OfferSlotState]:
    """Where each of the offer's Tier 2 slots stands now (#142). "gone" when the slot is no
    longer the organization's or has left the Vault (taken out, deleted by a new analysis);
    "held_here" / "sold_here" when this offer holds it; "sold_elsewhere" when another deal
    bought it; "not_held" when this offer is archived, or Sent or Won but no longer holds the
    slot (released in the Vault, or a restored Won deal kept off it), unless another deal
    bought it; "held_elsewhere" when only other Sent deals hold it; else "available"."""
    wanted = list(dict.fromkeys(slot_ids))
    if not wanted:
        return {}
    marks = ", ".join("?" for _ in wanted)
    rows = conn.execute(
        "SELECT s.id, s.status FROM placement_slots s JOIN productions p"
        f" ON p.id = s.production_id WHERE p.org_id = ? AND s.id IN ({marks})",
        (org_id, *wanted),
    ).fetchall()
    in_vault = {row["id"] for row in rows if row["status"] in INVENTORY}
    all_deals = org_deals(conn, org_id)
    me = next((d for d in all_deals if d.offer_id == offer_id), None)
    # A Sent or Won deal that holds nothing, or an archived one, has lost what it once held.
    could_hold = me is not None and (me.archived or me.status in HOLDING)
    deals = slot_deals(all_deals, released_pairs(conn, org_id))
    states: dict[int, OfferSlotState] = {}
    for slot_id in wanted:
        if slot_id not in in_vault:
            states[slot_id] = "gone"
            continue
        refs = deals.get(slot_id, [])
        here = next((r.hold for r in refs if r.offer_id == offer_id), "none")
        others = {r.hold for r in refs if r.offer_id != offer_id}
        if here == "sold":
            states[slot_id] = "sold_here"
        elif "sold" in others:
            states[slot_id] = "sold_elsewhere"
        elif here == "reserved":
            states[slot_id] = "held_here"
        elif could_hold:
            states[slot_id] = "not_held"
        elif "reserved" in others:
            states[slot_id] = "held_elsewhere"
        else:
            states[slot_id] = "available"
    return states


def sync_slot_statuses(conn: sqlite3.Connection, org_id: int) -> None:
    """Forgets the releases of deals that are archived or no longer Sent or Won, then sets
    every published, reserved or sold slot of the organization to the status its deals give
    it. Slots in any other status are never touched. Does not commit: it runs inside the
    caller's transaction."""
    conn.execute(
        "DELETE FROM slot_releases WHERE offer_id IN (SELECT id FROM offers WHERE org_id = ?"
        " AND (archived_at IS NOT NULL OR status NOT IN (?, ?)))",
        (org_id, *HOLDING),
    )
    deals = slot_deals(org_deals(conn, org_id), released_pairs(conn, org_id))
    marks = ", ".join("?" for _ in INVENTORY)
    rows = conn.execute(
        "SELECT s.id, s.status FROM placement_slots s JOIN productions p"
        f" ON p.id = s.production_id WHERE p.org_id = ? AND s.status IN ({marks})",
        (org_id, *INVENTORY),
    ).fetchall()
    changes = [
        (wanted, row["id"])
        for row in rows
        if (wanted := held_status(deals.get(row["id"], []))) != row["status"]
    ]
    conn.executemany(
        f"UPDATE placement_slots SET status = ? WHERE id = ? AND status IN ({marks})",
        [(wanted, slot_id, *INVENTORY) for wanted, slot_id in changes],
    )


def sync_all(conn: sqlite3.Connection) -> None:
    """Syncs the slots of every organization and commits. Safe to run again: it only writes
    what differs, so a second run changes nothing. Run at startup, so deals that were Sent or
    Won before holds existed (#136) hold their slots."""
    try:
        for row in conn.execute("SELECT id FROM organizations").fetchall():
            sync_slot_statuses(conn, row["id"])
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def release(
    conn: sqlite3.Connection, org_id: int, slot_id: int, offer_id: int, now: datetime
) -> bool:
    """Ends the deal's hold on the slot and commits; the deal keeps its status. False, with
    nothing changed, when the slot or the offer is not the organization's or the deal does
    not hold the slot."""
    owned = conn.execute(
        "SELECT 1 FROM placement_slots s JOIN productions p ON p.id = s.production_id"
        " WHERE s.id = ? AND p.org_id = ?",
        (slot_id, org_id),
    ).fetchone()
    if owned is None:
        return False
    refs = slot_deals(org_deals(conn, org_id), released_pairs(conn, org_id)).get(slot_id, [])
    if not any(ref.offer_id == offer_id and ref.hold != "none" for ref in refs):
        return False
    try:
        conn.execute(
            "INSERT OR IGNORE INTO slot_releases (slot_id, offer_id, released_at) VALUES (?, ?, ?)",
            (slot_id, offer_id, now.isoformat()),
        )
        sync_slot_statuses(conn, org_id)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return True
