"""The picture each Vault card shows, made without anyone asking (#191).

A reserved or sold slot shows its buyer's product, an available one the first suggested brand
that has a product image, and every other slot an unbranded still of its scene. `decorate`
sets the picture on each slot and lists the ones still missing; `claim` and `run` make those in
the background, two at a time. A picture that failed is not tried again for ten minutes, so a
broken image model never slows the Vault down or is called on every read."""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass

from app.models.db import connect
from app.models.schemas import PreviewVariant, VaultSlot
from app.services.cache import CacheMissError
from app.services.images import ImageClient, packshot_path
from app.services.llm import LlmError
from app.services.orgs import fold
from app.services.previews import PreviewError, card_variant, generate_preview, generate_still
from app.services.vault import INVENTORY

logger = logging.getLogger(__name__)

FAILED_COOLDOWN_S = 600
WORKERS = 2


@dataclass(frozen=True)
class Want:
    """The picture a slot's card should show."""

    slot_id: int
    brand: str | None  # None: the unbranded scene still
    variant: PreviewVariant


_lock = threading.Lock()
_in_flight: set[Want] = set()
_failed: dict[Want, float] = {}


def _now() -> float:
    return time.monotonic()


def reset() -> None:
    """Forgets every claim and failure (tests start from a clean state)."""
    with _lock:
        _in_flight.clear()
        _failed.clear()


def _holder(slot: VaultSlot) -> str | None:
    """The brand holding the slot: the newest deal that sold it, else the newest reserving it."""
    for hold in ("sold", "reserved"):
        for deal in slot.deals:  # newest first
            if deal.hold == hold:
                return deal.brand
    return None


def want_for(slot: VaultSlot, has_image: Callable[[str], bool]) -> Want | None:
    """The picture the slot's card should show; None for an internal or unsafe slot or one
    outside the Vault's inventory. A held slot shows its buyer's product, or the still when the
    buyer has no product image or is blocked on it: never another brand's product."""
    if slot.is_internal or slot.safety_flag or slot.status not in INVENTORY:
        return None
    variant = card_variant(slot.integration_level)
    holder = _holder(slot)
    if holder is not None:
        blocked = {fold(b.brand) for b in slot.blocked_brands}
        usable = fold(holder) not in blocked and has_image(holder)
        return Want(slot.id, holder if usable else None, variant)
    for suggested in slot.suggested_brands:
        if has_image(suggested.brand):
            return Want(slot.id, suggested.brand, variant)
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
    return slot.still_url, None


def _met(slot: VaultSlot, want: Want) -> bool:
    url, brand = shown(slot, want)
    if url is None:
        return False
    return want.brand is None or (brand is not None and fold(brand) == fold(want.brand))


def is_pending(want: Want) -> bool:
    """Whether the want's picture is being made now."""
    with _lock:
        return want in _in_flight


def claim(wants: Iterable[Want]) -> list[Want]:
    """The wants that may be made now, marked in flight: not already being made and not failed
    within `FAILED_COOLDOWN_S`."""
    now = _now()
    claimed: list[Want] = []
    with _lock:
        for want in wants:
            failed_at = _failed.get(want)
            if want in _in_flight or (
                failed_at is not None and now - failed_at < FAILED_COOLDOWN_S
            ):
                continue
            _failed.pop(want, None)
            _in_flight.add(want)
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


def _one(org_id: int, want: Want, media_base: str, client: ImageClient) -> None:
    try:
        with closing(connect()) as conn:
            made = _make(conn, org_id, want, media_base, client)
    except (LlmError, CacheMissError, PreviewError, OSError, sqlite3.Error) as error:
        logger.warning("vault picture failed slot=%s brand=%s: %s", want.slot_id, want.brand, error)
        made = False
    with _lock:
        _in_flight.discard(want)
        if made:
            _failed.pop(want, None)
        else:  # failed, or fell back: do not try again on every read
            _failed[want] = _now()


def run(org_id: int, wants: Sequence[Want], media_base: str, client: ImageClient) -> None:
    """Makes the claimed wants, at most `WORKERS` at a time, each on its own connection. Never
    raises: a failure is logged and waits out the cooldown. Every claim is released."""
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for future in [pool.submit(_one, org_id, w, media_base, client) for w in wants]:
                future.result()
    except Exception:  # a bug in a worker must not kill the background task runner
        logger.exception("vault pictures: run failed")
        with _lock:
            for want in wants:
                if want in _in_flight:
                    _in_flight.discard(want)
                    _failed[want] = _now()


def decorate(org_id: int, slots: Sequence[VaultSlot]) -> tuple[list[VaultSlot], list[Want]]:
    """The slots with the picture each card shows (`image_url`, `image_brand`,
    `image_pending`), and the wants whose picture is still missing."""
    images: dict[str, bool] = {}

    def has_image(brand: str) -> bool:
        key = fold(brand)
        if key not in images:
            images[key] = packshot_path(org_id, brand) is not None
        return images[key]

    decorated: list[VaultSlot] = []
    unmet: list[Want] = []
    for slot in slots:
        want = want_for(slot, has_image)
        url, brand = shown(slot, want)
        decorated.append(
            slot.model_copy(
                update={
                    "image_url": url,
                    "image_brand": brand,
                    "image_pending": want is not None and is_pending(want),
                }
            )
        )
        if want is not None and not _met(slot, want):
            unmet.append(want)
    return decorated, unmet
