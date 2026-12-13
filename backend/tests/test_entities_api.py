import sqlite3

from fastapi.testclient import TestClient

import app.api.entities
import app.api.orgs
import app.api.sponsors
import app.services.orgs
import scripts.seed_org
from app.models.schemas import CreatorCreate, EntityCreate, Organization, SponsorCreate
from app.services.orgs import add_creator, add_entity, add_sponsor, create_org

VIDRA = {"name": "Vidra Productions", "kind": "production_company"}


def test_entities_crud_in_the_header_org(client: TestClient, org_headers: dict[str, str]) -> None:
    created = client.post("/api/entities", headers=org_headers, json=VIDRA)
    assert created.status_code == 201, created.text
    entity = created.json()
    assert {k: entity[k] for k in VIDRA} == VIDRA and isinstance(entity["id"], int)
    assert client.get("/api/entities", headers=org_headers).json() == [entity]
    again = client.post("/api/entities", headers=org_headers, json=VIDRA)
    assert again.status_code == 409
    assert again.json()["detail"] == "Vidra Productions already exists"
    deleted = client.delete(f"/api/entities/{entity['id']}", headers=org_headers)
    assert deleted.status_code == 204
    assert client.get("/api/entities", headers=org_headers).json() == []


def test_entities_are_listed_by_name(client: TestClient, org_headers: dict[str, str]) -> None:
    for name in ("vidra", "Global Records", "Selly"):
        client.post("/api/entities", headers=org_headers, json={"name": name, "kind": "label"})
    names = [e["name"] for e in client.get("/api/entities", headers=org_headers).json()]
    assert names == ["Global Records", "Selly", "vidra"]


def test_entities_are_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    theirs, _ = add_entity(conn, other.id, EntityCreate(name="Theirs", kind="label"))
    assert client.get("/api/entities", headers=org_headers).json() == []
    r = client.delete(f"/api/entities/{theirs.id}", headers=org_headers)
    assert r.status_code == 404
    assert conn.execute("SELECT 1 FROM entities WHERE id = ?", (theirs.id,)).fetchone()


def test_delete_entity_in_use_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    selly, _ = add_entity(conn, org.id, EntityCreate(name="Selly Media Network", kind="agency"))
    add_creator(conn, org.id, CreatorCreate(name="Selly", entity_id=selly.id))
    r = client.delete(f"/api/entities/{selly.id}", headers=org_headers)
    assert r.status_code == 409
    assert r.json()["detail"] == "Selly Media Network is still used by 1 creators and 0 productions"
    assert conn.execute("SELECT 1 FROM entities WHERE id = ?", (selly.id,)).fetchone()


def test_bad_kind_is_422(client: TestClient, org_headers: dict[str, str]) -> None:
    r = client.post("/api/entities", headers=org_headers, json={"name": "X", "kind": "brand"})
    assert r.status_code == 422


def _fill(conn: sqlite3.Connection, org_id: int, entities: int, creators: list[str]) -> None:
    for n in range(entities):
        add_entity(conn, org_id, EntityCreate(name=f"E{n}", kind="label"))
    for n, status in enumerate(creators):
        creator, _ = add_creator(conn, org_id, CreatorCreate(name=f"C{n}"))
        conn.execute("UPDATE creators SET index_status = ? WHERE id = ?", (status, creator.id))
    conn.commit()


def test_setup_status_matches_the_database(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    _fill(conn, org.id, 2, ["ready", "indexing", "pending"])
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"), by_user=True)
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Coca-Cola", category="soft_drinks"), by_user=True
    )
    add_sponsor(conn, org.id, SponsorCreate(brand="Fanta", category="soft_drinks"))  # market (#182)
    other = create_org(conn, "Other Org")
    _fill(conn, other.id, 1, ["pending"])
    add_sponsor(conn, other.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    r = client.get(f"/api/orgs/{org.id}", headers=org_headers)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "organization": org.model_dump(mode="json"),
        "entities_count": 2,
        "creators_count": 3,
        "sponsors_count": 2,
        "creators_indexing": 2,
    }


def test_endpoints_use_the_seed_functions() -> None:  # AC 7
    assert app.api.orgs.create_org is scripts.seed_org.create_org
    assert app.api.entities.add_entity is scripts.seed_org.add_entity
    # `seed_org.import_sponsors_csv` saves every row through `orgs.add_sponsor`.
    assert app.api.sponsors.add_sponsor is app.services.orgs.add_sponsor


def test_entity_names_are_stripped_and_case_duplicates_are_409(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    blank = client.post("/api/entities", headers=org_headers, json={"name": "  ", "kind": "label"})
    assert (blank.status_code, blank.json()["detail"]) == (422, "Type a name")
    first = client.post(
        "/api/entities", headers=org_headers, json={"name": " NIBIRU ", "kind": "label"}
    )
    assert first.status_code == 201 and first.json()["name"] == "NIBIRU"
    again = client.post(
        "/api/entities", headers=org_headers, json={"name": "nibiru", "kind": "label"}
    )
    assert again.status_code == 409
