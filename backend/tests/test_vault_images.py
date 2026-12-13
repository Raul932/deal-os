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
from app.services.slots import save_analysis
from app.services.vault_images import Want, claim, decorate, run, shown, want_for
from app.services.vault_overview import vault_slot
from tests.test_previews import FakeImages, png
from tests.test_slots_api import UNSAFE_SPOT
from tests.test_slots_service import DRINK, FOOD, SCENES_A, production

BASE = "http://testserver/"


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
    slot = vslot(previews=[preview("Lidl", "hero")], still_url="still.png")
    assert shown(slot, Want(7, "Pepsi", "hero")) == ("still.png", None)
    assert shown(slot, Want(7, None, "hero")) == ("still.png", None)
    assert shown(slot, None) == (None, None)


def test_decorate_lists_unmet_wants(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "packshots").mkdir()
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("red", (40, 40)))
    missing = vslot(id=1, suggested_brands=suggested("Fanta", "Pepsi"), still_url="s1.png")
    done = vslot(id=2, suggested_brands=suggested("Pepsi"), previews=[preview("Pepsi", "hero")])
    still = vslot(id=3, still_url="s3.png")
    draft = vslot(id=4, status="draft")
    slots, unmet = decorate(1, [missing, done, still, draft])
    assert unmet == [Want(1, "Pepsi", "hero")]
    assert [(s.image_url, s.image_brand) for s in slots] == [
        ("s1.png", None),
        ("Pepsi-hero.png", "Pepsi"),
        ("s3.png", None),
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


def test_failed_want_waits_for_cooldown(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(vault_images, "_now", lambda: clock[0])
    sid = slot_ids["soft_drinks"]
    want = Want(sid, None, "hero")
    failing = FakeImages(fail=True)
    run(org.id, claim([want]), BASE, failing)  # does not raise
    assert len(failing.calls) == 1
    clock[0] += vault_images.FAILED_COOLDOWN_S - 1
    assert claim([want]) == []
    clock[0] += 2
    assert claim([want]) == [want]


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
    assert (tmp_path / f"media/previews/slot-{food}-still.png").is_file()
    previews = conn.execute(
        "SELECT preview_paths_json FROM placement_slots WHERE id = ?", (drink,)
    ).fetchone()[0]
    assert f"slot-{drink}-pepsi-hero.png" in previews
    still = conn.execute("SELECT still_path FROM placement_slots WHERE id = ?", (food,)).fetchone()[
        0
    ]
    assert still == f"media/previews/slot-{food}-still.png"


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
    assert (tmp_path / f"media/previews/slot-{sid}-still.png").is_file()
    assert claim([want]) == []  # the brand want waits out the cooldown, no retry per read
