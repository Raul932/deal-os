"""The Vault overview and the slot routes (#136)."""

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import Organization
from app.services.images import ImageClient
from app.services.orgs import create_org
from app.services.slots import save_analysis
from tests.test_holds import deal, status_of
from tests.test_previews import FakeImages, png
from tests.test_slots_service import DRINK, SCENES_A, production
from tests.test_vault import add_production, add_slot
from tests.test_vault_images import RejectedImages

OVERVIEW = "/api/vault/overview"


def slot_url(slot_id: int) -> str:
    return f"/api/vault/slots/{slot_id}"


def test_overview_lists_inventory_with_deals_and_totals(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    film = add_production(conn, org.id, "Film A")
    free = add_slot(conn, film, "soft_drinks", value=5000.0)
    held = add_slot(conn, film, "coffee", value=7000.0)
    add_slot(conn, film, "telecom", status="draft", value=3000.0)
    add_slot(conn, film, "beer", status="draft", value=4000.0, safety=True)
    internal = add_slot(conn, film, "music_sync", status="draft", value=8000.0)
    conn.execute("UPDATE placement_slots SET is_internal = 1 WHERE id = ?", (internal,))
    add_slot(conn, add_production(conn, other.id, "Film B"), "soft_drinks", value=9000.0)
    conn.commit()
    offer = deal(conn, org.id, [held], "sent")
    deal(conn, other.id, [], "sent")

    body = client.get(OVERVIEW, headers=org_headers).json()

    assert [s["id"] for s in body["slots"]] == [free, held]
    assert body["totals"] == {
        "in_review": {"count": 1, "value_eur": 3000.0},
        "available": {"count": 1, "value_eur": 5000.0},
        "reserved": {"count": 1, "value_eur": 7000.0},
        "sold": {"count": 0, "value_eur": 0.0},
    }
    assert body["slots"][0]["deals"] == []
    assert body["slots"][1]["status"] == "reserved"
    (ref,) = body["slots"][1]["deals"]
    assert (ref["offer_id"], ref["brand"], ref["status"], ref["hold"], ref["released"]) == (
        offer,
        "Pepsi",
        "sent",
        "reserved",
        False,
    )


def test_overview_of_an_empty_vault(client: TestClient, org_headers: dict[str, str]) -> None:
    body = client.get(OVERVIEW, headers=org_headers).json()
    assert body["slots"] == []
    assert body["totals"]["available"] == {"count": 0, "value_eur": 0.0}


def test_archiving_a_sent_deal_frees_the_slot(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    offer = deal(conn, org.id, [slot], "sent")
    assert client.get(OVERVIEW, headers=org_headers).json()["slots"][0]["status"] == "reserved"
    r = client.patch(f"/api/offers/{offer}", json={"archived": True}, headers=org_headers)
    assert r.status_code == 200
    (listed,) = client.get(OVERVIEW, headers=org_headers).json()["slots"]
    assert listed["status"] == "published"
    assert listed["deals"] == []


def test_price_change_and_take_out(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    draft = deal(conn, org.id, [slot])  # a Draft deal does not stop either change

    r = client.patch(slot_url(slot), json={"value_eur": 6100.456}, headers=org_headers)
    assert r.status_code == 200
    assert r.json()["value_eur"] == 6100.46
    assert r.json()["status"] == "published"
    assert [d["offer_id"] for d in r.json()["deals"]] == [draft]
    row = conn.execute(
        "SELECT value_eur, price_edited FROM placement_slots WHERE id = ?", (slot,)
    ).fetchone()
    assert (row["value_eur"], row["price_edited"]) == (6100.46, 1)

    r = client.patch(slot_url(slot), json={"published": False}, headers=org_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "approved"
    assert r.json()["value_eur"] == 6100.46
    assert client.get(OVERVIEW, headers=org_headers).json()["slots"] == []
    # Out of the Vault, it is no longer the Vault's to change.
    r = client.patch(slot_url(slot), json={"value_eur": 7000}, headers=org_headers)
    assert r.status_code == 409


def test_reserved_and_sold_slots_refuse_changes(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    film = add_production(conn, org.id, "Film A")
    reserved = add_slot(conn, film, "soft_drinks", value=5000.0)
    sold = add_slot(conn, film, "coffee", value=7000.0)
    deal(conn, org.id, [reserved], "sent", brand="Pepsi")
    deal(conn, org.id, [sold], "won", brand="Fanta")
    for slot, status in ((reserved, "reserved"), (sold, "sold")):
        for body in ({"value_eur": 100}, {"published": False}):
            r = client.patch(slot_url(slot), json=body, headers=org_headers)
            assert r.status_code == 409
            assert r.json()["detail"] == f"Only an available slot can change: this one is {status}"
        assert status_of(conn, slot) == status
    values = [
        r["value_eur"] for r in conn.execute("SELECT value_eur FROM placement_slots ORDER BY id")
    ]
    assert values == [5000.0, 7000.0]


def test_bad_updates(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    film = add_production(conn, org.id, "Film A")
    slot = add_slot(conn, film, "soft_drinks")
    internal = add_slot(conn, film, "music_sync")
    conn.execute("UPDATE placement_slots SET is_internal = 1 WHERE id = ?", (internal,))
    theirs = add_slot(conn, add_production(conn, other.id, "Film B"), "soft_drinks")
    conn.commit()

    for body in ({}, {"value_eur": 0}, {"value_eur": -5}, {"value_eur": 0.004}):
        r = client.patch(slot_url(slot), json=body, headers=org_headers)
        assert r.status_code == 422, body
    for body in ({"published": True}, {"status": "sold"}, {"value_eur": "abc"}):
        r = client.patch(slot_url(slot), json=body, headers=org_headers)
        assert r.status_code == 422, body
    for unknown in (theirs, internal, 9999):
        r = client.patch(slot_url(unknown), json={"value_eur": 100}, headers=org_headers)
        assert r.status_code == 404
        assert r.json()["detail"] == f"Unknown slot: {unknown}"
    assert status_of(conn, slot) == "published"
    assert status_of(conn, theirs) == "published"


def test_release_route(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    offer = deal(conn, org.id, [slot], "sent")
    url = f"{slot_url(slot)}/release"

    r = client.post(url, json={"offer_id": offer}, headers=org_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "published"
    (ref,) = r.json()["deals"]
    assert (ref["offer_id"], ref["status"], ref["hold"], ref["released"]) == (
        offer,
        "sent",
        "none",
        True,
    )

    again = client.post(url, json={"offer_id": offer}, headers=org_headers)
    assert again.status_code == 409
    assert again.json()["detail"] == "That deal does not hold this slot"
    unknown_offer = client.post(url, json={"offer_id": 9999}, headers=org_headers)
    assert unknown_offer.status_code == 409
    unknown_slot = client.post(
        f"{slot_url(9999)}/release", json={"offer_id": offer}, headers=org_headers
    )
    assert unknown_slot.status_code == 404
    # Released, the slot can change again.
    r = client.patch(slot_url(slot), json={"value_eur": 5200}, headers=org_headers)
    assert r.status_code == 200


def test_price_bounds(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    conn.commit()
    bodies = (
        '{"value_eur": 50000000}',
        '{"value_eur": Infinity}',
        '{"value_eur": NaN}',
        '{"value_eur": 0}',
        '{"value_eur": -1}',
    )
    for raw in bodies:
        r = client.patch(
            slot_url(slot),
            content=raw,
            headers={**org_headers, "Content-Type": "application/json"},
        )
        assert r.status_code == 422, raw


# --- the picture on each card (#191) -----------------------------------------------------


def scripted_slot(
    conn: sqlite3.Connection, org: Organization, status: str, brands: list[str]
) -> tuple[int, int]:
    """A soft-drinks slot of Script A with its scenes saved, and its production's ID."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [DRINK])
    (sid,) = [
        r["id"]
        for r in conn.execute("SELECT id FROM placement_slots WHERE production_id = ?", (pid,))
    ]
    suggested = [{"brand": b, "reason": "fits", "is_affinity": False} for b in brands]
    with conn:
        conn.execute(
            "UPDATE placement_slots SET status = ?, suggested_brands_json = ? WHERE id = ?",
            (status, json.dumps(suggested), sid),
        )
    return sid, pid


def add_packshot(tmp_path: Path, slug: str) -> None:
    (tmp_path / "packshots").mkdir(exist_ok=True)
    (tmp_path / "packshots" / f"{slug}.png").write_bytes(png("red", (40, 40)))


def test_overview_makes_missing_pictures(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
    tmp_path: Path,
) -> None:
    sid, _ = scripted_slot(conn, org, "published", ["Pepsi"])
    add_packshot(tmp_path, "pepsi")
    fake = FakeImages()
    use_image.append(fake)
    (first,) = client.get(OVERVIEW, headers=org_headers).json()["slots"]
    assert first["image_pending"] is True
    assert first["image_url"] is None
    # The test client ran the background job before it returned.
    (second,) = client.get(OVERVIEW, headers=org_headers).json()["slots"]
    assert second["image_url"].endswith(f"slot-{sid}-pepsi-hero.png")
    assert second["image_brand"] == "Pepsi"
    assert second["image_pending"] is False
    assert len(fake.calls) == 1


def test_overview_still_without_packshot(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
) -> None:
    sid, _ = scripted_slot(conn, org, "published", ["Pepsi"])
    use_image.append(FakeImages())
    client.get(OVERVIEW, headers=org_headers)
    (slot,) = client.get(OVERVIEW, headers=org_headers).json()["slots"]
    assert slot["image_brand"] is None
    assert f"slot-{sid}-still-" in slot["image_url"]


def test_overview_survives_image_failure(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
) -> None:
    scripted_slot(conn, org, "published", ["Pepsi"])
    failing = RejectedImages()  # the model was paid and its answer is unusable
    use_image.append(failing)
    pending: list[bool] = []
    for _ in range(2):
        response = client.get(OVERVIEW, headers=org_headers)
        assert response.status_code == 200
        (slot,) = response.json()["slots"]
        assert slot["image_url"] is None
        pending.append(slot["image_pending"])
    assert len(failing.calls) == 1  # saved as failed: not called again on the next read
    assert pending == [True, False]  # the card stops waiting, so the page stops refreshing


def test_overview_demo_mode_cache_miss(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripted_slot(conn, org, "published", [])
    monkeypatch.setenv("DEMO_MODE", "1")
    fake = FakeImages()
    use_image.append(fake)
    for _ in range(2):
        response = client.get(OVERVIEW, headers=org_headers)
        assert response.status_code == 200
        (slot,) = response.json()["slots"]
        assert slot["image_url"] is None
    assert fake.calls == []


def test_publish_starts_pictures(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
) -> None:
    sid, pid = scripted_slot(conn, org, "approved", [])
    use_image.append(FakeImages())
    published = client.post(f"/api/productions/{pid}/publish", headers=org_headers)
    assert published.json()["published_slot_ids"] == [sid]
    (slot,) = client.get(OVERVIEW, headers=org_headers).json()["slots"]
    assert f"slot-{sid}-still-" in slot["image_url"]
    assert slot["image_pending"] is False


def test_publish_succeeds_when_pictures_cannot_start(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_image: list[ImageClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sid, pid = scripted_slot(conn, org, "approved", [])
    use_image.append(FakeImages())

    def boom(*args: object) -> list[object]:
        raise OSError("packshots unreadable")

    monkeypatch.setattr("app.services.vault_overview.unmet_images", boom)
    published = client.post(f"/api/productions/{pid}/publish", headers=org_headers)
    assert published.status_code == 200
    assert published.json()["published_slot_ids"] == [sid]
