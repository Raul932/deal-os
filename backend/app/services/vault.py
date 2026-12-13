"""The Vault: placement slots that sales has published, read for Tier 2. Phase 3 (#25, #27)
fills it and reuses `slot_from_row`."""

import json
import logging
import sqlite3
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models.schemas import (
    BlockedBrand,
    PreviewVariant,
    SceneRewrite,
    Slot,
    SlotPreview,
    SlotStatus,
    SuggestedBrand,
)
from app.services.creators import DEFAULT_COOLDOWN_DAYS
from app.services.orgs import brand_key, find_sponsor, fold
from app.services.severity import AskingBrand, age_days

logger = logging.getLogger(__name__)


class StoredPreview(BaseModel):
    """One `preview_paths_json` entry: `path` is relative to the app's base URL."""

    brand: str
    variant: PreviewVariant
    path: str


_SUGGESTED = TypeAdapter(list[SuggestedBrand])
_BLOCKED = TypeAdapter(list[BlockedBrand])
_PREVIEWS = TypeAdapter(list[StoredPreview])
_STRINGS = TypeAdapter(list[str])
_INTS = TypeAdapter(list[int])

SLOT_SELECT = (
    "SELECT s.*, p.title AS production_title, p.type AS production_type"
    " FROM placement_slots s JOIN productions p ON p.id = s.production_id"
)


def stored_previews(raw: str) -> list[StoredPreview]:
    """The `preview_paths_json` entries; `[]` for a column in an older format."""
    try:
        return _PREVIEWS.validate_json(raw)
    except ValidationError:
        return []


def _previews(raw: str, slot_id: int, media_base: str) -> list[SlotPreview]:
    return [
        SlotPreview(
            slot_id=slot_id, brand=p.brand, variant=p.variant, image_url=media_base + p.path
        )
        for p in stored_previews(raw)
    ]


def _date(raw: str | None) -> date | None:
    return date.fromisoformat(raw) if raw else None


def _still_path(row: sqlite3.Row) -> str | None:
    return row["still_path"] if "still_path" in row.keys() else None


def slot_from_row(row: sqlite3.Row, media_base: str) -> Slot:
    """A slot from a `SLOT_SELECT` row (slot columns plus production title and type).
    `media_base` is the app's base URL, ending in `/`: preview URLs start with it."""
    rewrite = row["rewrites_json"]
    return Slot(
        id=row["id"],
        production_id=row["production_id"],
        production_title=row["production_title"],
        production_type=row["production_type"],
        scene_number=row["scene_number"],
        scene_heading=row["scene_heading"],
        category=row["category"],
        integration_level=row["integration_level"],
        character=row["character"],
        fit_score=row["fit_score"],
        fit_reason=row["fit_reason"],
        safety_flag=bool(row["safety_flag"]),
        safety_reason=row["safety_reason"],
        value_eur=row["value_eur"],
        status=row["status"],
        is_internal=bool(row["is_internal"]),
        internal_kind=row["internal_kind"],
        source_lines=_STRINGS.validate_json(row["source_lines_json"]),
        suggested_brands=_SUGGESTED.validate_json(row["suggested_brands_json"]),
        blocked_brands=_BLOCKED.validate_json(row["blocked_brands_json"]),
        rewrite=SceneRewrite.model_validate(json.loads(rewrite)) if rewrite else None,
        previews=_previews(row["preview_paths_json"], row["id"], media_base),
        still_url=media_base + still if (still := _still_path(row)) else None,
        available_from=_date(row["available_from"]),
        available_to=_date(row["available_to"]),
        offer_ids=_INTS.validate_json(row["offer_ids_json"]),
    )


def brand_is_blocked(conn: sqlite3.Connection, org_id: int, blocked: str, names: set[str]) -> bool:
    """Whether the blocked brand is the asking brand: by name, or through the catalog entry
    that its name or an alias resolves to."""
    if brand_key(blocked) in names:
        return True
    sponsor = find_sponsor(conn, org_id, blocked)
    if sponsor is None:
        return False
    return any(brand_key(n) in names for n in (sponsor.brand, *sponsor.name_variants))


def _expired(
    conn: sqlite3.Connection, org_id: int, blocked: BlockedBrand, asking: AskingBrand, today: date
) -> bool:
    """Whether the post behind a saved block is past its cooldown today: the stricter of the
    asking brand's and the posted brand's cooldown, as `severity` counts it. A block with no
    post as evidence never expires."""
    exposure = blocked.exposure
    if exposure is None:
        return False
    posted = find_sponsor(conn, org_id, exposure.brand)
    cooldown = max(asking.cooldown_days, posted.cooldown_days if posted else DEFAULT_COOLDOWN_DAYS)
    return age_days(exposure.posted_at, today) > cooldown


def query_vault(
    conn: sqlite3.Connection,
    org_id: int,
    category: str | None,
    adjacent: Sequence[str],
    asking: AskingBrand,
    today: date,
    media_base: str,
) -> list[Slot]:
    """The org's published, safe slots in the brief's category or an adjacent one that are
    available on `today`, never one that blocks the asking brand (by name, name variant or
    catalog alias). A row that cannot be read is skipped and logged. Own category first, then
    adjacent; within each, fit high to low (none last), then value high to low, then id."""
    own = fold(category) if category else None
    wanted: set[str] = {fold(c) for c in adjacent}
    if own:
        wanted.add(own)
    if not wanted:
        return []
    marks = ", ".join("?" for _ in wanted)
    rows = conn.execute(
        f"{SLOT_SELECT} WHERE p.org_id = ? AND s.status = 'published' AND s.safety_flag = 0"
        " AND s.is_internal = 0"
        f" AND LOWER(s.category) IN ({marks})"
        " ORDER BY s.fit_score IS NULL, s.fit_score DESC, s.value_eur DESC, s.id",
        (org_id, *sorted(wanted)),
    ).fetchall()
    names = {brand_key(n) for n in (asking.brand, *asking.name_variants)}
    slots: list[Slot] = []
    for row in rows:
        try:
            slot = slot_from_row(row, media_base)
        except ValueError as error:  # includes pydantic's ValidationError and bad JSON
            logger.warning("query_vault: skipped slot %s: %s", row["id"], error)
            continue
        if slot.available_from and slot.available_from > today:
            continue
        if slot.available_to and slot.available_to < today:
            continue
        if any(
            brand_is_blocked(conn, org_id, b.brand, names)
            and not _expired(conn, org_id, b, asking, today)
            for b in slot.blocked_brands
        ):
            continue
        slots.append(slot)
    # Stable sort: own category first, keeping the SQL order inside each group.
    return sorted(slots, key=lambda s: fold(s.category) != own)


def slots_from_rows(rows: Sequence[sqlite3.Row], where: str, media_base: str) -> list[Slot]:
    """The slots of `rows`; a row that cannot be read is skipped and logged."""
    slots: list[Slot] = []
    for row in rows:
        try:
            slots.append(slot_from_row(row, media_base))
        except ValueError as error:  # includes pydantic's ValidationError and bad JSON
            logger.warning("%s: skipped slot %s: %s", where, row["id"], error)
    return slots


# The Vault is inventory: with no status filter it lists what sales can sell or has sold.
INVENTORY = ("published", "reserved", "sold")


def list_vault(
    conn: sqlite3.Connection,
    org_id: int,
    *,
    category: str | None = None,
    status: SlotStatus | None = None,
    production_id: int | None = None,
    media_base: str,
) -> list[Slot]:
    """The organization's slots: published, reserved and sold ones, or only those in `status`
    when given. `category` matches case- and accent-insensitively. Flagged slots are listed
    (Tier 2 leaves them out). By production, then scene, then ID."""
    where = ["p.org_id = ?", "s.is_internal = 0"]
    params: list[object] = [org_id]
    if status is None:
        where.append(f"s.status IN ({', '.join('?' for _ in INVENTORY)})")
        params.extend(INVENTORY)
    else:
        where.append("s.status = ?")
        params.append(status)
    if production_id is not None:
        where.append("s.production_id = ?")
        params.append(production_id)
    rows = conn.execute(
        f"{SLOT_SELECT} WHERE {' AND '.join(where)} ORDER BY s.production_id, s.scene_number, s.id",
        params,
    ).fetchall()
    slots = slots_from_rows(rows, "list_vault", media_base)
    if category:
        wanted = fold(category)
        slots = [s for s in slots if fold(s.category) == wanted]
    return slots
