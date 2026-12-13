"""Which picture a Vault card wants, and the background job that makes it (#191, Task 2)."""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.models.schemas import (
    BlockedBrand,
    DealRef,
    Organization,
    SlotHold,
    SlotPreview,
    SuggestedBrand,
    VaultSlot,
)
from app.services import vault_images
from app.services.cache import CacheMissError
from app.services.images import ImageRejectedError
from app.services.llm import LlmError
from app.services.previews import still_key, still_rel_path
from app.services.slots import save_analysis
from app.services.vault_images import Want, claim, decorate, run, shown, want_for
from app.services.vault_overview import vault_slot
from tests.test_previews import FakeImages, png
from tests.test_slots_api import UNSAFE_SPOT
from tests.test_slots_service import DRINK, FOOD, SCENES_A, production

BASE = "http://testserver/"
REAL_FAILURES_PATH = vault_images._failures_path  # pyright: ignore[reportPrivateUsage]


class RejectedImages(FakeImages):
    """The model answers (and is paid) but the answer is unusable."""

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        self.calls.append((prompt, reference_png))
        raise ImageRejectedError("Gemini image: no image in the answer (blocked or empty)")


def vslot(**overrides: Any) -> VaultSlot:
    fields: dict[str, Any] = {
        "id": 7,
        "production_id": 1,
        "production_title": "Weekend la mare",
        "production_type": "film",
        "scene_number": 3,
        "scene_heading": "INT. CAFENEA — ZI",
        "category": "soft_drinks",
        "integration_level": "prop",
        "safety_flag": False,
        "value_eur": 12000.0,
        "status": "published",
        "is_internal": False,
        "source_lines": ["x"],
        "suggested_brands": [],
        "blocked_brands": [],
        "previews": [],
        "offer_ids": [],
        "deals": [],
    }
    fields.update(overrides)
    return VaultSlot.model_validate(fields)


def still_of(slot: VaultSlot) -> str:
    """The still URL a slot's current scene, category and level call for."""
    key = still_key(
        slot.production_id,
        slot.scene_number,
        slot.scene_heading,
        slot.category,
        slot.integration_level,
    )
    return "http://x/" + still_rel_path(slot.id, key)


def suggested(*brands: str) -> list[SuggestedBrand]:
    return [SuggestedBrand(brand=b, reason="fits", is_affinity=False) for b in brands]


def deal(offer_id: int, brand: str, hold: SlotHold) -> DealRef:
    status = "won" if hold == "sold" else "sent"
    return DealRef(
        offer_id=offer_id,
        brand=brand,
        status=status,
        created_at=datetime(2026, 12, 13, tzinfo=UTC),
        hold=hold,
        released=False,
    )


def preview(brand: str, variant: str) -> SlotPreview:
    return SlotPreview.model_validate(
        {"slot_id": 7, "brand": brand, "variant": variant, "image_url": f"{brand}-{variant}.png"}
    )


def images_of(*brands: str) -> Callable[[str], bool]:
    return lambda brand: brand in brands


def test_want_buyer_brand_when_sold() -> None:
    slot = vslot(
        status="sold",
        suggested_brands=suggested("Pepsi"),
        deals=[deal(2, "Lidl", "reserved"), deal(1, "Coca-Cola", "sold")],
    )
    assert want_for(slot, images_of("Pepsi", "Lidl", "Coca-Cola")) == Want(7, "Coca-Cola", "hero")


def test_want_reserved_newest_deal() -> None:
    slot = vslot(
        status="reserved", deals=[deal(3, "Pepsi", "reserved"), deal(2, "Lidl", "reserved")]
    )
    assert want_for(slot, images_of("Pepsi", "Lidl")) == Want(7, "Pepsi", "hero")


def test_want_first_suggested_with_image() -> None:
    slot = vslot(suggested_brands=suggested("Fanta", "Pepsi", "Coca-Cola"))
    assert want_for(slot, images_of("Pepsi", "Coca-Cola")) == Want(7, "Pepsi", "hero")


def test_want_still_when_no_brand_has_image() -> None:
    slot = vslot(suggested_brands=suggested("Fanta"), integration_level="subtle")
    assert want_for(slot, images_of()) == Want(7, None, "subtle")


def test_want_still_when_buyer_has_no_image() -> None:
    slot = vslot(
        status="reserved", suggested_brands=suggested("Pepsi"), deals=[deal(1, "Lidl", "reserved")]
    )
    assert want_for(slot, images_of("Pepsi")) == Want(7, None, "hero")


def test_want_still_when_buyer_blocked() -> None:
    slot = vslot(
        status="sold",
        blocked_brands=[BlockedBrand(brand="pepsi", reason="Cast conflict")],
        deals=[deal(1, "Pepsi", "sold")],
    )
    assert want_for(slot, images_of("Pepsi")) == Want(7, None, "hero")


def test_no_want_for_internal_unsafe_draft() -> None:
    has = images_of("Pepsi")
    assert want_for(vslot(is_internal=True), has) is None
    assert want_for(vslot(safety_flag=True), has) is None
    assert want_for(vslot(status="draft"), has) is None
    assert want_for(vslot(status="approved"), has) is None


def test_shown_prefers_wanted_variant() -> None:
    slot = vslot(previews=[preview("pepsi", "subtle"), preview("Pepsi", "hero")])
    assert shown(slot, Want(7, "Pepsi", "hero")) == ("Pepsi-hero.png", "Pepsi")
    only_subtle = vslot(previews=[preview("Pepsi", "subtle")])
    assert shown(only_subtle, Want(7, "Pepsi", "hero")) == ("Pepsi-subtle.png", "Pepsi")


def test_shown_falls_back_to_still_while_brand_preview_missing() -> None:
    slot = vslot(previews=[preview("Lidl", "hero")])
    slot = slot.model_copy(update={"still_url": still_of(slot)})
    assert shown(slot, Want(7, "Pepsi", "hero")) == (still_of(slot), None)
    assert shown(slot, Want(7, None, "hero")) == (still_of(slot), None)
    assert shown(slot, None) == (None, None)


def test_shown_ignores_a_still_of_another_scene_or_level() -> None:
    slot = vslot(still_url=still_of(vslot(integration_level="subtle")))
    assert shown(slot, Want(7, None, "hero")) == (None, None)
    assert shown(vslot(still_url=still_of(vslot(id=8))), Want(7, None, "hero")) == (None, None)


def test_blocked_suggested_brand_is_skipped() -> None:
    slot = vslot(
        suggested_brands=suggested("Pepsi", "Glovo"),
        blocked_brands=[BlockedBrand(brand="pepsi", reason="Cast conflict")],
    )
    assert want_for(slot, images_of("Pepsi", "Glovo")) == Want(7, "Glovo", "hero")
    assert want_for(slot, images_of("Pepsi")) == Want(7, None, "hero")


def test_image_kind_tells_buyer_from_suggestion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "packshots").mkdir()
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("red", (40, 40)))
    offered = vslot(id=1, suggested_brands=suggested("Pepsi"), previews=[preview("Pepsi", "hero")])
    sold = vslot(
        id=2, status="sold", deals=[deal(1, "Pepsi", "sold")], previews=[preview("Pepsi", "hero")]
    )
    plain = vslot(id=3)
    plain = plain.model_copy(update={"still_url": still_of(plain)})
    slots, _ = decorate(1, [offered, sold, plain, vslot(id=4)])
    assert [s.image_kind for s in slots] == ["suggested", "buyer", "still", None]


def test_decorate_lists_unmet_wants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "packshots").mkdir()
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("red", (40, 40)))
    missing = vslot(id=1, suggested_brands=suggested("Fanta", "Pepsi"))
    missing = missing.model_copy(update={"still_url": still_of(missing)})
    done = vslot(id=2, suggested_brands=suggested("Pepsi"), previews=[preview("Pepsi", "hero")])
    still = vslot(id=3)
    still = still.model_copy(update={"still_url": still_of(still)})
    draft = vslot(id=4, status="draft")
    slots, unmet = decorate(1, [missing, done, still, draft])
    assert unmet == [Want(1, "Pepsi", "hero")]
    assert [(s.image_url, s.image_brand) for s in slots] == [
        (still_of(missing), None),
        ("Pepsi-hero.png", "Pepsi"),
        (still_of(still), None),
        (None, None),
    ]
    assert not any(s.image_pending for s in slots)
    claim(unmet)
    slots, _ = decorate(1, [missing])
    assert slots[0].image_pending


# --- the job, on a real database ---------------------------------------------------------


@pytest.fixture
def slot_ids(conn: sqlite3.Connection, org: Organization) -> dict[str, int]:
    """Org A's Script A production: food (scene 1), soft drinks (scene 3), a flagged spot."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, DRINK, UNSAFE_SPOT])
    rows = conn.execute(
        "SELECT id, category FROM placement_slots WHERE production_id = ?", (pid,)
    ).fetchall()
    return {r["category"]: r["id"] for r in rows}


@pytest.fixture
def pepsi_image(tmp_path: Path) -> None:
    (tmp_path / "packshots").mkdir(exist_ok=True)
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("red", (40, 40)))


def publish(conn: sqlite3.Connection, *slot_ids: int) -> None:
    with conn:
        for sid in slot_ids:
            conn.execute("UPDATE placement_slots SET status = 'published' WHERE id = ?", (sid,))


def test_claim_skips_in_flight(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    pepsi_image: None,
) -> None:
    sid = slot_ids["soft_drinks"]
    publish(conn, sid)
    want = Want(sid, "Pepsi", "hero")
    assert claim([want]) == [want]
    assert claim([want]) == []
    run(org.id, [want], BASE, FakeImages())
    assert not vault_images.is_pending(want)
    slot = vault_slot(conn, org.id, sid, BASE)
    assert slot is not None
    _, unmet = decorate(org.id, [slot.model_copy(update={"suggested_brands": suggested("Pepsi")})])
    assert unmet == []  # made: nothing left to claim
    assert claim([want]) == [want]  # the claim itself was released


def test_failed_want_is_never_retried_on_its_own(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vault_images, "_now", lambda: clock[0])
    sid = slot_ids["soft_drinks"]
    want = Want(sid, None, "hero")
    failing = RejectedImages()
    run(org.id, claim([want]), BASE, failing)  # does not raise
    assert len(failing.calls) == 1
    assert vault_images.has_failed(want)
    clock[0] += 24 * 3600
    assert claim([want]) == []
    vault_images.reset()  # a backend restart forgets what is in memory, not the failure
    assert claim([want]) == []
    other = Want(sid, "Pepsi", "hero")
    assert claim([other]) == [other]  # only that picture is held back


@pytest.mark.parametrize(
    "error",
    [
        LlmError("Gemini image: returned 402"),
        LlmError("Gemini image: rate limit, try again in a minute"),
        LlmError("Gemini image: returned 500"),
        CacheMissError("images: not cached and DEMO_MODE is on"),
        OSError("disk full"),
        sqlite3.OperationalError("database is locked"),
    ],
)
def test_error_that_costs_nothing_to_retry_is_not_a_permanent_failure(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vault_images, "_now", lambda: clock[0])

    def boom(*_args: object) -> bool:
        raise error

    monkeypatch.setattr(vault_images, "_make", boom)
    want = Want(slot_ids["soft_drinks"], None, "hero")
    run(org.id, claim([want]), BASE, FakeImages())
    assert not vault_images.has_failed(want)
    assert not vault_images.is_pending(want)
    clock[0] += vault_images.BACKOFF_S + 1  # a quota answer's back-off is over
    assert claim([want]) == [want]


def test_crash_in_run_marks_no_want_as_failed(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(*_args: object) -> None:
        raise RuntimeError("a bug in a worker")

    monkeypatch.setattr(vault_images, "_one", crash)
    wants = [
        Want(slot_ids["soft_drinks"], None, "hero"),
        Want(slot_ids["food_delivery"], None, "hero"),
    ]
    run(org.id, claim(wants), BASE, FakeImages())  # does not raise
    for want in wants:
        assert not vault_images.has_failed(want)
        assert not vault_images.is_pending(want)  # the claim is released
    assert claim(wants) == wants


def test_failure_is_keyed_on_what_the_picture_depicts(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    pepsi_image: None,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    slot = vslot(id=sid, suggested_brands=suggested("Pepsi"))
    (want,) = decorate(org.id, [slot])[1]
    run(org.id, claim([want]), BASE, RejectedImages())
    assert vault_images.has_failed(want)
    same, _ = decorate(org.id, [slot])
    assert claim(decorate(org.id, [slot])[1]) == []  # the same picture stays failed
    assert same[0].image_pending is False
    # the scene changed: a fresh attempt
    (changed,) = decorate(org.id, [slot.model_copy(update={"scene_heading": "EXT. PLAJA"})])[1]
    assert claim([changed]) == [changed]
    vault_images.reset()
    # the packshot changed: a fresh attempt
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("blue", (40, 40)))
    (repacked,) = decorate(org.id, [slot])[1]
    assert claim([repacked]) == [repacked]
    # a buyer's picture and a suggested one are different pictures
    assert vault_images._failure_key(Want(1, "Pepsi", "hero")) != vault_images._failure_key(  # pyright: ignore[reportPrivateUsage]
        Want(1, "Pepsi", "hero", suggested=True)
    )


def test_failures_file_is_outside_the_shared_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "shared-cache"))
    path = REAL_FAILURES_PATH()
    assert path == tmp_path / vault_images.FAILED_FILE
    assert "cache" not in path.relative_to(tmp_path).parts


def test_run_makes_brand_preview_and_still(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    pepsi_image: None,
    tmp_path: Path,
) -> None:
    drink, food = slot_ids["soft_drinks"], slot_ids["food_delivery"]
    fake = FakeImages()
    wants = [Want(drink, "Pepsi", "hero"), Want(food, None, "hero")]
    run(org.id, claim(wants), BASE, fake)
    assert len(fake.calls) == 2
    assert (tmp_path / f"media/previews/slot-{drink}-pepsi-hero.png").is_file()
    assert len(list((tmp_path / "media/previews").glob(f"slot-{food}-still-*.png"))) == 1
    previews = conn.execute(
        "SELECT preview_paths_json FROM placement_slots WHERE id = ?", (drink,)
    ).fetchone()[0]
    assert f"slot-{drink}-pepsi-hero.png" in previews
    still = conn.execute("SELECT still_path FROM placement_slots WHERE id = ?", (food,)).fetchone()[
        0
    ]
    assert still.startswith(f"media/previews/slot-{food}-still-")


def test_run_falls_back_to_still_on_preview_error(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    fake = FakeImages()
    want = Want(sid, "Ursus", "hero")  # no product image: generate_preview refuses
    run(org.id, claim([want]), BASE, fake)
    ((_, reference),) = fake.calls
    assert reference is None
    assert len(list((tmp_path / "media/previews").glob(f"slot-{sid}-still-*.png"))) == 1
    assert claim([want]) == []  # the brand want is not retried on its own


def test_stale_claim_is_taken_back(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vault_images, "_now", lambda: clock[0])
    want = Want(7, None, "hero")
    assert claim([want]) == [want]  # the job never runs
    clock[0] += vault_images.CLAIM_TTL_S - 1
    assert vault_images.is_pending(want)
    assert claim([want]) == []
    clock[0] += 2
    assert not vault_images.is_pending(want)  # the card stops waiting
    assert claim([want]) == [want]  # and is retried


def test_quota_answer_backs_off_every_picture(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vault_images, "_now", lambda: clock[0])
    drink, food = slot_ids["soft_drinks"], slot_ids["food_delivery"]
    quota = FakeImages(fail=True, message="Gemini image: returned 402")
    run(org.id, claim([Want(drink, None, "hero")]), BASE, quota)
    assert len(quota.calls) == 1
    other = Want(food, None, "hero")
    assert claim([other]) == []  # a different picture waits too
    clock[0] += vault_images.BACKOFF_S + 1
    assert claim([other]) == [other]


def test_server_error_does_not_back_off(
    conn: sqlite3.Connection, org: Organization, slot_ids: dict[str, int]
) -> None:
    run(org.id, claim([Want(slot_ids["soft_drinks"], None, "hero")]), BASE, FakeImages(fail=True))
    other = Want(slot_ids["food_delivery"], None, "hero")
    assert claim([other]) == [other]


def test_at_most_two_pictures_at_once_across_runs(
    conn: sqlite3.Connection, org: Organization, slot_ids: dict[str, int]
) -> None:
    import threading
    import time

    state = {"now": 0, "peak": 0}
    guard = threading.Lock()

    class Slow(FakeImages):
        def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
            with guard:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.05)
            with guard:
                state["now"] -= 1
            return super().generate_image(prompt, reference_png)

    slow = Slow()
    ids = [slot_ids["soft_drinks"], slot_ids["food_delivery"]]
    wants = [Want(i, None, v) for i in ids for v in ("hero", "subtle")]
    threads = [threading.Thread(target=run, args=(org.id, claim([w]), BASE, slow)) for w in wants]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(slow.calls) >= 1
    assert state["peak"] <= vault_images.WORKERS
