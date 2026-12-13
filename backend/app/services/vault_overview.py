"""The Vault screen's data (#136): the inventory slots with the deals that list each one, the
totals per status, the organization's own assets with their deals and scene fits (#138), and
the two changes sales makes to an available slot (a new price, taking it out of the Vault).
Holds come from `holds`; every sum goes through `pricing`; the picture on each card comes from
`vault_images` (#191)."""

import math
import sqlite3
from collections.abc import Iterable, Sequence

from app.models.schemas import (
    DealRef,
    OwnAsset,
    Slot,
    SlotStatus,
    StatusTotal,
    VaultOverview,
    VaultSlot,
    VaultSlotUpdate,
    VaultTotals,
)
from app.services import holds, own_assets, vault_images
from app.services.pricing import cents, offer_total
from app.services.vault import SLOT_SELECT, list_vault, slot_from_row
from app.services.vault_images import Want


class VaultConflict(Exception):
    """The slot's status does not allow the change (409)."""


class VaultInvalid(Exception):
    """The update itself is not valid (422)."""


def _with_deals(slot: Slot, deals: Sequence[DealRef]) -> VaultSlot:
    return VaultSlot(**dict(slot), deals=list(deals))


def _total(values: Iterable[float]) -> StatusTotal:
    prices = list(values)
    return StatusTotal(count=len(prices), value_eur=offer_total(prices))


def _slot_deals(conn: sqlite3.Connection, org_id: int) -> dict[int, list[DealRef]]:
    return holds.slot_deals(holds.org_deals(conn, org_id), holds.released_pairs(conn, org_id))


def own_asset(conn: sqlite3.Connection, org_id: int, asset_id: int) -> OwnAsset | None:
    """One own asset with its live deals and scene fits; None outside the organization."""
    row = own_assets.get_asset(conn, org_id, asset_id)
    if row is None:
        return None
    deals = holds.asset_deals(holds.org_deals(conn, org_id)).get(row.key, [])
    fits = own_assets.scene_fits(conn, org_id).get(row.key, [])
    return own_assets.to_own_asset(conn, row, deals, fits)


def _assets(conn: sqlite3.Connection, org_id: int) -> list[OwnAsset]:
    deals = holds.asset_deals(holds.org_deals(conn, org_id))
    fits = own_assets.scene_fits(conn, org_id)
    return [
        own_assets.to_own_asset(conn, row, deals.get(row.key, []), fits.get(row.key, []))
        for row in own_assets.list_assets(conn, org_id)
    ]


def _inventory(
    conn: sqlite3.Connection, org_id: int, media_base: str
) -> tuple[list[VaultSlot], list[Want]]:
    deals = _slot_deals(conn, org_id)
    slots = [
        _with_deals(slot, deals.get(slot.id, []))
        for slot in list_vault(conn, org_id, media_base=media_base)
    ]
    return vault_images.decorate(org_id, slots, conn)


def unmet_images(conn: sqlite3.Connection, org_id: int, media_base: str) -> list[Want]:
    """The pictures the organization's Vault cards still miss."""
    return _inventory(conn, org_id, media_base)[1]


def overview(conn: sqlite3.Connection, org_id: int, media_base: str) -> VaultOverview:
    """The organization's published, reserved and sold sponsor slots, by production, scene and
    id, each with its live deals and its card's picture; the totals; and its own assets,
    events first. `in_review` counts the sponsor slots that are still draft or approved and not
    flagged unsafe."""
    return overview_and_unmet(conn, org_id, media_base)[0]


def overview_and_unmet(
    conn: sqlite3.Connection, org_id: int, media_base: str
) -> tuple[VaultOverview, list[Want]]:
    """`overview`, and the pictures its cards still miss."""
    slots, unmet = _inventory(conn, org_id, media_base)

    def of(status: SlotStatus) -> StatusTotal:
        return _total(s.value_eur for s in slots if s.status == status)

    in_review = conn.execute(
        "SELECT s.value_eur FROM placement_slots s JOIN productions p ON p.id = s.production_id"
        " WHERE p.org_id = ? AND s.is_internal = 0 AND s.safety_flag = 0"
        " AND s.status IN ('draft', 'approved')",
        (org_id,),
    ).fetchall()
    totals = VaultTotals(
        in_review=_total(row["value_eur"] for row in in_review),
        available=of("published"),
        reserved=of("reserved"),
        sold=of("sold"),
    )
    return VaultOverview(totals=totals, slots=slots, assets=_assets(conn, org_id)), unmet


def _row(conn: sqlite3.Connection, org_id: int, slot_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        f"{SLOT_SELECT} WHERE s.id = ? AND p.org_id = ? AND s.is_internal = 0", (slot_id, org_id)
    ).fetchone()
    return row


def vault_slot(
    conn: sqlite3.Connection, org_id: int, slot_id: int, media_base: str
) -> VaultSlot | None:
    """The organization's sponsor slot in any status, with its live deals; None when it is
    unknown, internal or another organization's."""
    row = _row(conn, org_id, slot_id)
    if row is None:
        return None
    deals = _slot_deals(conn, org_id).get(slot_id, [])
    (slot,), _ = vault_images.decorate(
        org_id, [_with_deals(slot_from_row(row, media_base), deals)], conn
    )
    return slot


def update_vault_slot(
    conn: sqlite3.Connection,
    org_id: int,
    slot_id: int,
    update: VaultSlotUpdate,
    media_base: str,
) -> VaultSlot | None:
    """Reprices an available slot, takes it out of the Vault (back to approved in its
    production's review), or both. None when the slot is not the organization's sponsor slot.
    `VaultInvalid` for an empty update or a price that is not a positive finite number;
    `VaultConflict` for a slot that is not available. A price is rounded to cents and marked
    as set by hand. Saved deals keep the price they were built with."""
    if update.value_eur is None and update.published is None:
        raise VaultInvalid("Send a value_eur, published: false or both")
    value = update.value_eur
    if value is not None:
        try:
            value = cents(value) if math.isfinite(value) else 0.0
        except ArithmeticError:  # a number too large to round
            value = 0.0
        if value <= 0:
            raise VaultInvalid("value_eur must be at least 0.01")
    row = _row(conn, org_id, slot_id)
    if row is None:
        return None
    if row["status"] != "published":
        raise VaultConflict(f"Only an available slot can change: this one is {row['status']}")
    status: SlotStatus = "approved" if update.published is False else "published"
    with conn:
        changed = conn.execute(
            "UPDATE placement_slots SET status = ?, value_eur = COALESCE(?, value_eur),"
            " price_edited = CASE WHEN ? IS NULL THEN price_edited ELSE 1 END"
            " WHERE id = ? AND status = 'published'",
            (status, value, value, slot_id),
        ).rowcount
    if changed == 0:
        raise VaultConflict("The slot changed: reload the Vault")
    return vault_slot(conn, org_id, slot_id, media_base)
