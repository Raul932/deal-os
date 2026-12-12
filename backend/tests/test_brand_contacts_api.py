import sqlite3

from fastapi.testclient import TestClient

from app.models.schemas import Organization
from app.services.brand_contacts import best_contact, import_contacts
from app.services.llm import ModelClient
from app.services.orgs import create_org
from tests.test_radar_api import scanned_glovo
from tests.test_radar_graph import seed_wolt_campaign


def lidl(conn: sqlite3.Connection, org: Organization) -> int:
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Lidl",
                "handles": ["lidlromania"],
                "value": "presa@lidl.ro",
                "kind": "generic",
                "sourceUrl": "https://corporate.lidl.ro/presa",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    return contact.id


def test_patch_sets_status(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    contact_id = lidl(conn, org)
    r = client.patch(
        f"/api/brand-contacts/{contact_id}", json={"status": "verified"}, headers=org_headers
    )
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["status"]) == (contact_id, "verified")


def test_patch_rejects_unknown_status(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    contact_id = lidl(conn, org)
    r = client.patch(
        f"/api/brand-contacts/{contact_id}", json={"status": "maybe"}, headers=org_headers
    )
    assert r.status_code == 422


def test_patch_other_org_is_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    contact_id = lidl(conn, org)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    r = client.patch(
        f"/api/brand-contacts/{contact_id}", json={"status": "verified"}, headers=other
    )
    assert r.status_code == 404


def test_opportunity_carries_its_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Glovo",
                "handles": ["glovoromania"],
                "value": "press@glovoapp.com",
                "kind": "generic",
                "sourceUrl": "https://about.glovoapp.com/press",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    glovo = scanned_glovo(client, org_headers, use_llm)
    assert glovo["contact"]["value"] == "press@glovoapp.com"
    assert glovo["contact"]["status"] == "unverified"


def test_patch_rejects_unknown_keys(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:  # review S4
    contact_id = lidl(conn, org)
    r = client.patch(
        f"/api/brand-contacts/{contact_id}",
        json={"status": "verified", "value": "x@y.ro"},
        headers=org_headers,
    )
    assert r.status_code == 422
