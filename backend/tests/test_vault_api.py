"""`GET /api/vault`: the organization's Vault with its filters (#25, AC 4)."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import Organization, Slot
from app.services.orgs import create_org
from tests.test_vault import add_production, add_slot


@pytest.fixture
def vault(conn: sqlite3.Connection, org: Organization) -> dict[str, int]:
    """Production 1: food delivery and beverages published, a draft. Production 2: food
    delivery sold. Another org: a published food delivery slot."""
    one = add_production(conn, org.id, "Film A")
    two = add_production(conn, org.id, "Film B")
    ids = {
        "one": one,
        "two": two,
        "food": add_slot(conn, one, "food_delivery"),
        "drinks": add_slot(conn, one, "beverages"),
        "draft": add_slot(conn, one, "food_delivery", status="draft"),
        "sold": add_slot(conn, two, "food_delivery", status="sold"),
    }
    other = create_org(conn, "Other Org")
    add_slot(conn, add_production(conn, other.id, "Film C"), "food_delivery")
    conn.commit()
    return ids


def listed(client: TestClient, headers: dict[str, str], **params: str | int) -> list[int]:
    r = client.get("/api/vault", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return [Slot.model_validate(s).id for s in r.json()]


def test_vault_default_lists_inventory(
    client: TestClient, org_headers: dict[str, str], vault: dict[str, int]
) -> None:
    assert listed(client, org_headers) == [vault["food"], vault["drinks"], vault["sold"]]


def test_vault_filter_category(
    client: TestClient, org_headers: dict[str, str], vault: dict[str, int]
) -> None:
    assert listed(client, org_headers, category="Food_Delivery") == [vault["food"], vault["sold"]]


def test_vault_filter_status(
    client: TestClient, org_headers: dict[str, str], vault: dict[str, int]
) -> None:
    assert listed(client, org_headers, status="sold") == [vault["sold"]]
    assert listed(client, org_headers, status="draft") == [vault["draft"]]
    r = client.get("/api/vault", headers=org_headers, params={"status": "lost"})
    assert r.status_code == 422


def test_vault_filter_production(
    client: TestClient, org_headers: dict[str, str], vault: dict[str, int]
) -> None:
    assert listed(client, org_headers, production_id=vault["one"]) == [
        vault["food"],
        vault["drinks"],
    ]


def test_vault_lists_flagged_slots(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], vault: dict[str, int]
) -> None:
    flagged = add_slot(conn, vault["two"], "beverages", safety=True)
    conn.commit()
    assert flagged in listed(client, org_headers)


def test_vault_other_org_sees_none(
    client: TestClient, conn: sqlite3.Connection, vault: dict[str, int]
) -> None:
    other = {"X-Org-Id": str(create_org(conn, "Third Org").id)}
    assert listed(client, other) == []
    assert listed(client, other, production_id=vault["one"]) == []
