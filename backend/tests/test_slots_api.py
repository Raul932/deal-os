"""`PATCH /api/slots/{id}` and `POST /api/productions/{id}/publish` (#25, AC 2 and AC 3)."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.graphs.production import PricedOpportunity
from app.models.schemas import Organization, ProductionAnalysis, Slot
from app.services.orgs import create_org
from app.services.slots import save_analysis
from tests.test_slots_service import DRINK, FOOD, PHONE, SCENES_A, priced, production

_SPOT = priced(4, "beverages", 4000.0)
UNSAFE_SPOT = PricedOpportunity(
    opportunity=_SPOT.opportunity.model_copy(
        update={"safety_flag": True, "safety_reason": "Risky joke"}
    ),
    value_eur=_SPOT.value_eur,
    cast_median_views=None,
)


@pytest.fixture
def slots(conn: sqlite3.Connection, org: Organization) -> list[int]:
    """Org A's production with four draft slots: food (scene 1), telecom (2), soft drinks (3)
    and a flagged beverages spot (4)."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, PHONE, DRINK, UNSAFE_SPOT])
    rows = conn.execute(
        "SELECT id FROM placement_slots WHERE production_id = ? ORDER BY scene_number", (pid,)
    ).fetchall()
    return [r["id"] for r in rows]


def pid_of(conn: sqlite3.Connection, slot_id: int) -> int:
    return conn.execute(
        "SELECT production_id FROM placement_slots WHERE id = ?", (slot_id,)
    ).fetchone()[0]


def analysis(client: TestClient, headers: dict[str, str], pid: int) -> dict[int, Slot]:
    r = client.get(f"/api/productions/{pid}", headers=headers)
    assert r.status_code == 200
    return {s.id: s for s in ProductionAnalysis.model_validate(r.json()).slots}


def patch(client: TestClient, headers: dict[str, str], slot_id: int, body: object) -> int:
    return client.patch(f"/api/slots/{slot_id}", headers=headers, json=body).status_code


def test_patch_approve_persists(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    r = client.patch(f"/api/slots/{slots[0]}", headers=org_headers, json={"status": "approved"})
    assert r.status_code == 200, r.text
    assert Slot.model_validate(r.json()).status == "approved"
    assert analysis(client, org_headers, pid_of(conn, slots[0]))[slots[0]].status == "approved"


def test_patch_reject_and_reprice_persist(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    slot = slots[1]
    assert patch(client, org_headers, slot, {"status": "rejected"}) == 200
    r = client.patch(f"/api/slots/{slot}", headers=org_headers, json={"value_eur": 12345.678})
    assert r.status_code == 200 and r.json()["value_eur"] == 12345.68
    saved = analysis(client, org_headers, pid_of(conn, slot))[slot]
    assert (saved.status, saved.value_eur) == ("rejected", 12345.68)


def test_patch_approve_and_reprice_together(
    client: TestClient, org_headers: dict[str, str], slots: list[int]
) -> None:
    r = client.patch(
        f"/api/slots/{slots[0]}",
        headers=org_headers,
        json={"status": "approved", "value_eur": 15000},
    )
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["value_eur"]) == ("approved", 15000.0)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"status": None, "value_eur": None},
        {"value_eur": 0},
        {"value_eur": -5},
        {"value_eur": 0.004},
    ],
)
def test_patch_invalid_body_422(
    client: TestClient, org_headers: dict[str, str], slots: list[int], body: object
) -> None:
    assert patch(client, org_headers, slots[0], body) == 422


def test_patch_cannot_approve_flagged_slot(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    flagged = slots[3]
    r = client.patch(f"/api/slots/{flagged}", headers=org_headers, json={"status": "approved"})
    assert r.status_code == 409
    assert "unsafe" in r.json()["detail"].lower()
    # it can still be rejected or repriced, and publishing never picks it up
    assert patch(client, org_headers, flagged, {"value_eur": 5000}) == 200
    pid = pid_of(conn, flagged)
    assert client.post(f"/api/productions/{pid}/publish", headers=org_headers).json() == {
        "published_slot_ids": []
    }
    assert analysis(client, org_headers, pid)[flagged].status == "draft"


def test_patch_published_slot_409(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    assert patch(client, org_headers, slots[0], {"status": "approved"}) == 200
    pid = pid_of(conn, slots[0])
    assert client.post(f"/api/productions/{pid}/publish", headers=org_headers).status_code == 200
    assert patch(client, org_headers, slots[0], {"status": "rejected"}) == 409
    assert patch(client, org_headers, slots[0], {"value_eur": 1}) == 409
    assert analysis(client, org_headers, pid)[slots[0]].status == "published"


def test_patch_other_org_404(
    client: TestClient, conn: sqlite3.Connection, slots: list[int]
) -> None:
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert patch(client, other, slots[0], {"status": "approved"}) == 404
    assert patch(client, other, 9999, {"status": "approved"}) == 404
    status = conn.execute(
        "SELECT status FROM placement_slots WHERE id = ?", (slots[0],)
    ).fetchone()[0]
    assert status == "draft"


def test_publish_only_approved(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    food, phone, drink, flagged = slots
    for slot in (drink, food):
        assert patch(client, org_headers, slot, {"status": "approved"}) == 200
    assert patch(client, org_headers, phone, {"status": "rejected"}) == 200
    pid = pid_of(conn, food)

    r = client.post(f"/api/productions/{pid}/publish", headers=org_headers)

    assert r.status_code == 200
    assert r.json() == {"published_slot_ids": sorted([food, drink])}
    after = analysis(client, org_headers, pid)
    assert {s: after[s].status for s in slots} == {
        food: "published",
        drink: "published",
        phone: "rejected",
        flagged: "draft",
    }


def test_publish_is_idempotent(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], slots: list[int]
) -> None:
    pid = pid_of(conn, slots[0])
    url = f"/api/productions/{pid}/publish"
    assert client.post(url, headers=org_headers).json() == {"published_slot_ids": []}
    assert patch(client, org_headers, slots[0], {"status": "approved"}) == 200
    assert client.post(url, headers=org_headers).json() == {"published_slot_ids": [slots[0]]}
    assert client.post(url, headers=org_headers).json() == {"published_slot_ids": []}
    assert analysis(client, org_headers, pid)[slots[0]].status == "published"


def test_publish_other_org_404(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slots: list[int],
) -> None:
    assert patch(client, org_headers, slots[0], {"status": "approved"}) == 200
    pid = pid_of(conn, slots[0])
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.post(f"/api/productions/{pid}/publish", headers=other).status_code == 404
    assert analysis(client, org_headers, pid)[slots[0]].status == "approved"
