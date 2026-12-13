"""The picture each Vault card shows, made without anyone asking (#191).

A reserved or sold slot shows its buyer's product, an available one the first suggested brand
that has a product image, and every other slot an unbranded still of its scene. `decorate`
sets the picture on each slot and lists the ones still missing; `claim` and `run` make those in
the background, two at a time. A picture whose paid call returned an unusable answer is saved
as failed in the data folder (not in the shared cache: failures are per machine) and never made
again on its own, not even after a restart, until what it depicts changes (the scene, the
packshot): a broken image model never spends credits on every read. A quota or billing answer,
a demo-mode cache miss, a disk or database error costs nothing to retry and is left to the
back-off. Asking for the preview by hand (`POST /slots/{id}/preview`) still makes it."""

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from app.config import data_dir
from app.models.db import connect
from app.models.schemas import ImageKind, PreviewVariant, VaultSlot
from app.services.cache import CacheMissError
from app.services.images import ImageClient, ImageRejectedError, packshot_path
from app.services.llm import LlmError
from app.services.orgs import brand_key, fold
from app.services.previews import (
    PreviewError,
    card_variant,
    generate_preview,
    generate_still,
    still_key,
    still_rel_path,
)
from app.services.vault import INVENTORY, brand_is_blocked

logger = logging.getLogger(__name__)

FAILED_FILE = "vault-picture-failures.json"  # in the data folder, outside the shared cache/
CLAIM_TTL_S = 300  # a claim whose job never reported back is taken as free after this
BACKOFF_S = 600  # every picture waits this long after a quota or billing answer
WORKERS = 2
_QUOTA_ERROR = re.compile(r"\b(402|429)\b|rate limit|quota", re.IGNORECASE)


@dataclass(frozen=True)
class Want:
    """The picture a slot's card should show."""

    slot_id: int
    brand: str | None  # None: the unbranded scene still
    variant: PreviewVariant
    suggested: bool = field(default=False, compare=False)  # a suggested brand, not the buyer
    # What the picture depicts (scene, category, level, packshot): part of its failure key.
    inputs: str = field(default="", compare=False)


_lock = threading.Lock()
_in_flight: dict[Want, float] = {}  # want -> when it was claimed
_backoff_until = 0.0  # no picture is made before this time (quota or billing answer)
# At most `WORKERS` pictures are made at once, across every request and publish.
_gate = threading.BoundedSemaphore(WORKERS)


def _now() -> float:
    return time.monotonic()


def reset() -> None:
    """Forgets every claim and the back-off (tests start from a clean state). Failures live in
    the data folder and are not forgotten."""
    global _backoff_until
    with _lock:
        _in_flight.clear()
        _backoff_until = 0.0


def _failure_key(want: Want) -> str:
    """Slot, brand, variant, kind (buyer, suggested or still) and a hash of what the picture
    depicts: a changed scene or packshot, or a reused slot id, is a new picture."""
    kind = "still" if want.brand is None else ("suggested" if want.suggested else "buyer")
    brand = fold(want.brand) if want.brand else ""
    return f"{want.slot_id}|{brand}|{want.variant}|{kind}|{want.inputs}"


def _failures_path() -> Path:
    return data_dir() / FAILED_FILE


def _load_failed() -> set[str]:
    """The keys of the pictures that failed in this data folder. Call with `_lock` held."""
    try:
        keys: object = json.loads(_failures_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(keys, list):
        return set()
    return {k for k in cast(list[object], keys) if isinstance(k, str)}


def _remember_failed(want: Want) -> None:
    """Saves the want as failed, so it is never claimed again. Call with `_lock` held."""
    keys = _load_failed()
    keys.add(_failure_key(want))
    path = _failures_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(sorted(keys)), encoding="utf-8")
    os.replace(temp, path)


def has_failed(want: Want) -> bool:
    """Whether the want's picture failed before in this data folder."""
    with _lock:
        return _failure_key(want) in _load_failed()


def _holder(slot: VaultSlot) -> str | None:
    """The brand holding the slot: the newest deal that sold it, else the newest reserving it."""
    for hold in ("sold", "reserved"):
        for deal in slot.deals:  # newest first
            if deal.hold == hold:
                return deal.brand
    return None


def holder(slot: VaultSlot) -> str | None:
    """The brand holding the slot (the demo seed reports it); see `_holder`."""
    return _holder(slot)


def _blocked_by_name(slot: VaultSlot, brand: str) -> bool:
    return fold(brand) in {fold(b.brand) for b in slot.blocked_brands}


def want_for(
    slot: VaultSlot,
    has_image: Callable[[str], bool],
    blocked_check: Callable[[VaultSlot, str], bool] | None = None,
) -> Want | None:
    """The picture the slot's card should show; None for an internal or unsafe slot or one
    outside the Vault's inventory. A held slot shows its buyer's product, or the still when the
    buyer has no product image or is blocked on it: never another brand's product. An available
    slot shows its first suggested brand that has a product image and is not blocked on it
    (`blocked_check` says so; by name when not given)."""
    if slot.is_internal or slot.safety_flag or slot.status not in INVENTORY:
        return None
    variant = card_variant(slot.integration_level)
    holder = _holder(slot)
    if holder is not None:
        blocked = {fold(b.brand) for b in slot.blocked_brands}
        usable = fold(holder) not in blocked and has_image(holder)
        return Want(slot.id, holder if usable else None, variant)
    is_blocked = blocked_check or _blocked_by_name
    for suggested in slot.suggested_brands:
        if has_image(suggested.brand) and not is_blocked(slot, suggested.brand):
            return Want(slot.id, suggested.brand, variant, suggested=True)
    return Want(slot.id, None, variant)


def shown(slot: VaultSlot, want: Want | None) -> tuple[str | None, str | None]:
    """`(image_url, image_brand)` the card shows now: the wanted brand's preview (the wanted
    variant first), else the scene still while that preview is being made."""
    if want is None:
        return None, None
    if want.brand is not None:
        wanted = fold(want.brand)
        mine = [p for p in slot.previews if fold(p.brand) == wanted]
        mine.sort(key=lambda p: p.variant != want.variant)
        if mine:
            return mine[0].image_url, mine[0].brand
    return (slot.still_url if _still_current(slot) else None), None


def _still_current(slot: VaultSlot) -> bool:
    """Whether the slot's still depicts its scene, category and integration level as they are
    now (a still made for other ones, or by a slot that had this id before, is not)."""
    if slot.still_url is None:
        return False
    key = still_key(
        slot.production_id,
        slot.scene_number,
        slot.scene_heading,
        slot.category,
        slot.integration_level,
    )
    return slot.still_url.endswith(still_rel_path(slot.id, key))


def _met(slot: VaultSlot, want: Want) -> bool:
    url, brand = shown(slot, want)
    if url is None:
        return False
    return want.brand is None or (brand is not None and fold(brand) == fold(want.brand))


def is_pending(want: Want) -> bool:
    """Whether the want's picture is being made now."""
    with _lock:
        return _live(want, _now())


def _live(want: Want, now: float) -> bool:
    """Whether the want has a fresh claim; an older one (its job never ran) is dropped. Call
    with `_lock` held."""
    claimed_at = _in_flight.get(want)
    if claimed_at is None:
        return False
    if now - claimed_at >= CLAIM_TTL_S:
        del _in_flight[want]
        return False
    return True


def claim(wants: Iterable[Want]) -> list[Want]:
    """The wants that may be made now, marked in flight: not already being made, never failed
    in this data folder, and none at all while the model is backing off."""
    now = _now()
    claimed: list[Want] = []
    with _lock:
        if now < _backoff_until:
            return []
        failed = _load_failed()
        for want in wants:
            if _live(want, now) or _failure_key(want) in failed:
                continue
            _in_flight[want] = now
            claimed.append(want)
    return claimed


def _make(
    conn: sqlite3.Connection, org_id: int, want: Want, media_base: str, client: ImageClient
) -> bool:
    """Makes the want's picture. False when a brand preview fell back to the still."""
    if want.brand is None:
        generate_still(conn, org_id, want.slot_id, media_base, client)
        return True
    try:
        generate_preview(conn, org_id, want.slot_id, want.brand, want.variant, media_base, client)
        return True
    except PreviewError as error:  # blocked or no product image since the want was computed
        logger.info("vault picture slot=%s brand=%s: %s", want.slot_id, want.brand, error)
        generate_still(conn, org_id, want.slot_id, media_base, client)
        return False


def _back_off() -> None:
    global _backoff_until
    with _lock:
        _backoff_until = _now() + BACKOFF_S


def _backing_off() -> bool:
    with _lock:
        return _now() < _backoff_until


def _one(org_id: int, want: Want, media_base: str, client: ImageClient) -> None:
    with _gate:
        if _backing_off():  # another picture hit the quota: leave this one for later
            with _lock:
                _in_flight.pop(want, None)
            return
        permanent = False  # saved as failed: the model was paid and its answer was unusable
        try:
            with closing(connect()) as conn:
                permanent = not _make(conn, org_id, want, media_base, client)
        except (LlmError, CacheMissError, PreviewError, OSError, sqlite3.Error) as error:
            logger.warning(
                "vault picture failed slot=%s brand=%s: %s", want.slot_id, want.brand, error
            )
            # A quota or billing answer, a demo-mode miss, a disk or database error cost
            # nothing to retry: the claim is released and the back-off decides when.
            permanent = isinstance(error, ImageRejectedError)
            if isinstance(error, LlmError) and _QUOTA_ERROR.search(str(error)):
                logger.warning("vault pictures: the image model is out of quota, backing off")
                _back_off()
    with _lock:
        _in_flight.pop(want, None)
        if permanent:  # never tried again on its own
            _remember_failed_quietly(want)


def _remember_failed_quietly(want: Want) -> None:
    try:
        _remember_failed(want)
    except OSError as error:
        logger.warning("vault pictures: could not save failure of slot=%s: %s", want.slot_id, error)


def run(org_id: int, wants: Sequence[Want], media_base: str, client: ImageClient) -> None:
    """Makes the claimed wants, at most `WORKERS` at a time, each on its own connection. Never
    raises: a failure is logged. Every claim is released."""
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for future in [pool.submit(_one, org_id, w, media_base, client) for w in wants]:
                future.result()
    except Exception:  # a bug in a worker must not kill the background task runner
        logger.exception("vault pictures: run failed")
        with _lock:  # release only: a crash is not a failed picture, and some never started
            for want in wants:
                _in_flight.pop(want, None)


def decorate(
    org_id: int, slots: Sequence[VaultSlot], conn: sqlite3.Connection | None = None
) -> tuple[list[VaultSlot], list[Want]]:
    """The slots with the picture each card shows (`image_url`, `image_brand`, `image_kind`,
    `image_pending`), and the wants whose picture is still missing. With `conn`, a blocked
    brand is judged as `generate_preview` does (catalog aliases included)."""
    images: dict[str, bool] = {}

    def has_image(brand: str) -> bool:
        key = fold(brand)
        if key not in images:
            images[key] = packshot_path(org_id, brand) is not None
        return images[key]

    def blocked(slot: VaultSlot, brand: str) -> bool:
        if conn is None:
            return _blocked_by_name(slot, brand)
        names = {brand_key(brand)}
        return any(brand_is_blocked(conn, org_id, b.brand, names) for b in slot.blocked_brands)

    shas: dict[str, str] = {}

    def packshot_sha(brand: str) -> str:
        key = fold(brand)
        if key not in shas:
            path = packshot_path(org_id, brand)
            shas[key] = hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path else ""
        return shas[key]

    decorated: list[VaultSlot] = []
    unmet: list[Want] = []
    for slot in slots:
        want = want_for(slot, has_image, blocked)
        if want is not None:
            depicts = still_key(
                slot.production_id,
                slot.scene_number,
                slot.scene_heading,
                slot.category,
                slot.integration_level,
            )
            sha = packshot_sha(want.brand) if want.brand else ""
            want = replace(want, inputs=f"{depicts}:{sha}")
        url, brand = shown(slot, want)
        kind: ImageKind | None = None
        if url is not None and want is not None:
            kind = "still" if brand is None else ("suggested" if want.suggested else "buyer")
        decorated.append(
            slot.model_copy(
                update={
                    "image_url": url,
                    "image_brand": brand,
                    "image_kind": kind,
                    "image_pending": want is not None and is_pending(want),
                }
            )
        )
        if want is not None and not _met(slot, want):
            unmet.append(want)
    return decorated, unmet
