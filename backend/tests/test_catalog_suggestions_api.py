"""`/api/sponsors/suggestions` (#162)."""

import sqlite3

from fastapi.testclient import TestClient

from app.models.schemas import Organization, SponsorCreate
from app.services.brand_contacts import import_contacts
from app.services.catalog_suggestions import import_suggestions
from app.services.ledger import detect_creator
from app.services.orgs import add_sponsor, create_org
from tests.test_catalog_suggestions import SMILE, contact, seed
from tests.test_ledger import _instagram, make_creator_with_posts, transport  # pyright: ignore[reportPrivateUsage]

URL = "/api/sponsors/suggestions"


def listed(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    r = client.get(URL, headers=headers)
    assert r.status_code == 200, r.text
    return {s["brand"]: s["id"] for s in r.json()}


def test_list_approve_and_dismiss(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    seed(conn, org)
    ids = listed(client, org_headers)
    assert set(ids) == {"Smile Provide", "La Roche-Posay"}
    r = client.post(f"{URL}/{ids['Smile Provide']}/approve", headers=org_headers, json={})
    assert r.status_code == 201, r.text
    assert r.json()["competitors"] == ["Spotlight Oral Care", "Snow"]
    assert r.json()["name_variants"] == ["Smile Provide", "getsmileprovide"]
    assert "Smile Provide" in {
        s["brand"] for s in client.get("/api/sponsors", headers=org_headers).json()
    }
    r = client.post(f"{URL}/{ids['La Roche-Posay']}/dismiss", headers=org_headers)
    assert r.status_code == 204
    assert listed(client, org_headers) == {}


def test_approve_errors(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    seed(conn, org)
    ids = listed(client, org_headers)
    roche = f"{URL}/{ids['La Roche-Posay']}/approve"
    r = client.post(roche, headers=org_headers, json={})
    assert r.status_code == 422
    assert "category" in r.json()["detail"]
    assert client.post(roche, headers=org_headers, json={"category": "space"}).status_code == 422
    add_sponsor(conn, org.id, SponsorCreate(brand="Vichy", category="beauty"))
    r = client.post(roche, headers=org_headers, json={"brand": "Vichy", "category": "beauty"})
    assert r.status_code == 409
    other = create_org(conn, "Other Org")
    r = client.post(roche, headers={"X-Org-Id": str(other.id)}, json={"category": "beauty"})
    assert r.status_code == 404
    assert client.post(f"{URL}/999/dismiss", headers=org_headers).status_code == 404


def test_approval_renames_the_handle_rows_in_the_ledger(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    import_contacts(conn, org.id, [contact("Smile Provide", ["getsmileprovide"])], [])
    import_suggestions(conn, org.id, [SMILE], [])
    post = _instagram(
        "DdIG162", "Zambet nou", coauthors=["getsmileprovide"], paidPartnershipLabel=True
    )
    creator_id = make_creator_with_posts(conn, org.id, [post])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    before = conn.execute("SELECT brand, category FROM brand_exposures").fetchall()
    assert [tuple(r) for r in before] == [("getsmileprovide", "uncategorized")]
    ids = listed(client, org_headers)
    r = client.post(f"{URL}/{ids['Smile Provide']}/approve", headers=org_headers, json={})
    assert r.status_code == 201, r.text
    after = conn.execute("SELECT brand, category FROM brand_exposures").fetchall()
    assert [tuple(r) for r in after] == [("Smile Provide", "beauty")]
