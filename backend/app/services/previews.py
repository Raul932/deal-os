"""A slot's concept previews: the brand's product placed in the slot's scene, watermarked and
saved under `data/media/previews/`, with the path kept in the slot's `preview_paths_json`.
The same slot, brand and variant is served from there without calling the model again.
A slot's scene still (an unbranded product of its category) is kept in `still_path`."""

import hashlib
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

from PIL import Image
from pydantic import TypeAdapter

from app.config import data_dir
from app.models.schemas import (
    BlockedBrand,
    IntegrationLevel,
    PreviewVariant,
    SceneAnalysis,
    SlotPreview,
)
from app.services.images import (
    ImageClient,
    brand_slug,
    generate_image_cached,
    packshot_path,
    preview_prompt,
    stamp_concept_preview,
    still_prompt,
)
from app.services.llm import LlmError
from app.services.orgs import brand_key, fold
from app.services.productions import get_production
from app.services.slots import load_scenes
from app.services.vault import SLOT_SELECT, StoredPreview, brand_is_blocked, stored_previews

logger = logging.getLogger(__name__)

_STORED = TypeAdapter(list[StoredPreview])
_BLOCKED = TypeAdapter(list[BlockedBrand])


class PreviewError(Exception):
    """The preview cannot be made for this slot or brand; `status` is the HTTP status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _scene_characters(slot_character: str | None, cast: list[str | None], text: str) -> list[str]:
    """The slot's character, then the cast characters named in the scene text."""
    folded = fold(text)
    named = [c for c in cast if c and fold(c) in folded]
    return [c for c in (slot_character, *named) if c]


def card_variant(level: IntegrationLevel | None) -> PreviewVariant:
    """The picture a Vault card shows for a slot: `subtle` for a subtle spot, else `hero`."""
    return "subtle" if level == "subtle" else "hero"


def _offered_row(conn: sqlite3.Connection, org_id: int, slot_id: int) -> sqlite3.Row:
    """The slot's row when it can get a picture. `PreviewError` 404 for another organization's
    slot, 409 for an internal, unsafe or rejected one."""
    row = conn.execute(
        f"{SLOT_SELECT} WHERE s.id = ? AND p.org_id = ?", (slot_id, org_id)
    ).fetchone()
    if row is None:
        raise PreviewError(404, f"Unknown slot: {slot_id}")
    if row["is_internal"]:
        raise PreviewError(409, "Internal slots have no sponsor to preview")
    if row["safety_flag"]:
        raise PreviewError(409, "Unsafe slots are never offered, so they get no preview")
    if row["status"] == "rejected":
        raise PreviewError(409, "Rejected slots get no preview")
    return row


def _scene_and_characters(
    conn: sqlite3.Connection, org_id: int, row: sqlite3.Row
) -> tuple[SceneAnalysis, list[str]]:
    """The slot's scene and the characters to show in it. `PreviewError` 409 when the scene
    is not saved."""
    scenes = {s.scene_number: s for s in load_scenes(conn, row["production_id"])}
    scene = scenes.get(row["scene_number"])
    if scene is None:
        raise PreviewError(409, "The slot's scene is not saved: analyze the production again")
    production = get_production(conn, org_id, row["production_id"])
    cast = [m.character for m in production.cast] if production else []
    return scene, _scene_characters(row["character"], cast, scene.text)


def still_key(
    production_id: int,
    scene_number: int,
    heading: str,
    category: str,
    level: IntegrationLevel | None,
) -> str:
    """A short hash of what a still depicts: its scene, category and integration level. A slot
    whose id is reused, or whose category or level changes, gets a new still."""
    raw = "\x1f".join((str(production_id), str(scene_number), heading, category, level or ""))
    return hashlib.sha256(raw.encode()).hexdigest()[:10]


def still_rel_path(slot_id: int, key: str) -> str:
    return f"media/previews/slot-{slot_id}-still-{key}.png"


def write_atomically(target: Path, data: bytes) -> None:
    """Writes `data` to a temporary file next to `target`, then moves it into place: a reader
    or a crash never sees a half-written picture."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _stamped(raw: bytes) -> bytes:
    try:
        return stamp_concept_preview(raw)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise LlmError("Gemini image: the answer is not a valid image") from None


def generate_preview(
    conn: sqlite3.Connection,
    org_id: int,
    slot_id: int,
    brand: str,
    variant: PreviewVariant,
    media_base: str,
    client: ImageClient,
) -> SlotPreview:
    """The slot's watermarked preview for `brand` and `variant`, made once and then served from
    the slot. `PreviewError` 404 for another organization's slot, 409 for an internal, unsafe
    or rejected slot, 422 for an empty brand, a blocked brand or no packshot."""
    started = time.perf_counter()
    row = _offered_row(conn, org_id, slot_id)
    slug = brand_slug(brand)
    if not slug:
        raise PreviewError(422, "Send a brand name")
    names = {brand_key(brand)}
    if any(
        brand_is_blocked(conn, org_id, b.brand, names)
        for b in _BLOCKED.validate_json(row["blocked_brands_json"])
    ):
        raise PreviewError(422, f"{brand.strip()} is blocked on this slot: no preview")

    entries = stored_previews(row["preview_paths_json"])
    wanted = fold(brand)
    for entry in entries:
        if fold(entry.brand) == wanted and entry.variant == variant:
            if (data_dir() / entry.path).is_file():
                _log(slot_id, brand, variant, started, cached=True)
                return SlotPreview(
                    slot_id=slot_id,
                    brand=entry.brand,
                    variant=variant,
                    image_url=media_base + entry.path,
                )

    packshot = packshot_path(org_id, brand)
    if packshot is None:
        raise PreviewError(422, f"No packshot for {brand}: add data/packshots/{slug}.png")
    scene, characters = _scene_and_characters(conn, org_id, row)
    prompt = preview_prompt(scene, characters, variant)
    stamped = _stamped(generate_image_cached(prompt, packshot.read_bytes(), client))

    path = f"media/previews/slot-{slot_id}-{slug}-{variant}.png"
    target = data_dir() / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(stamped)
    with conn:
        # The image call took seconds: read the slot's list again inside the write lock, so a
        # preview saved meanwhile (the other variant) is merged, not overwritten.
        conn.execute("BEGIN IMMEDIATE")
        fresh = conn.execute(
            "SELECT preview_paths_json FROM placement_slots WHERE id = ?", (slot_id,)
        ).fetchone()
        current = stored_previews(fresh["preview_paths_json"] if fresh else "[]")
        kept = [e for e in current if not (fold(e.brand) == wanted and e.variant == variant)]
        kept.append(StoredPreview(brand=brand.strip(), variant=variant, path=path))
        conn.execute(
            "UPDATE placement_slots SET preview_paths_json = ? WHERE id = ?",
            (_STORED.dump_json(kept).decode("utf-8"), slot_id),
        )
    _log(slot_id, brand, variant, started, cached=False)
    return SlotPreview(
        slot_id=slot_id, brand=brand.strip(), variant=variant, image_url=media_base + path
    )


def generate_still(
    conn: sqlite3.Connection, org_id: int, slot_id: int, media_base: str, client: ImageClient
) -> str:
    """The URL of the slot's scene still: an unbranded product of the slot's category in its
    scene, watermarked, saved once as `media/previews/slot-<id>-still-<key>.png` and kept in
    `still_path`; the name carries `still_key`, so a still of another scene is made again.
    `PreviewError` as `generate_preview` for the slot itself (404, 409)."""
    started = time.perf_counter()
    row = _offered_row(conn, org_id, slot_id)
    path = still_rel_path(
        slot_id,
        still_key(
            row["production_id"],
            row["scene_number"],
            row["scene_heading"],
            row["category"],
            row["integration_level"],
        ),
    )
    target = data_dir() / path
    if not target.is_file():
        scene, characters = _scene_and_characters(conn, org_id, row)
        variant = card_variant(row["integration_level"])
        prompt = still_prompt(scene, characters, row["category"], variant)
        stamped = _stamped(generate_image_cached(prompt, None, client))
        write_atomically(target, stamped)
        _log(slot_id, "(still)", variant, started, cached=False)
    if row["still_path"] != path:
        with conn:
            conn.execute("UPDATE placement_slots SET still_path = ? WHERE id = ?", (path, slot_id))
    return media_base + path


def _log(slot_id: int, brand: str, variant: str, started: float, *, cached: bool) -> str:
    line = (
        f"preview slot={slot_id} brand={brand.strip()} variant={variant}"
        f" took {time.perf_counter() - started:.2f}s cached={cached}"
    )
    logger.info(line)
    return line
