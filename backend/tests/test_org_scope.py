import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import Organization
from scripts.seed_org import seed_demo_org


def test_list_orgs_comes_from_the_database(client: TestClient, conn: sqlite3.Connection) -> None:
    assert client.get("/api/orgs").json() == []  # AC 8
    seed_demo_org(conn)
    body = client.get("/api/orgs").json()
    assert [o["name"] for o in body] == ["Global Records Group"]
    assert body[0]["slug"] == "global-records-group"


def test_create_org_then_use_its_id(client: TestClient) -> None:
    created = client.post("/api/orgs", json={"name": "New Agency"})
    assert created.status_code == 201
    org_id = created.json()["id"]
    r = client.get(f"/api/orgs/{org_id}", headers={"X-Org-Id": str(org_id)})
    assert r.status_code == 200


def test_duplicate_org_is_409(client: TestClient) -> None:
    assert client.post("/api/orgs", json={"name": "Same"}).status_code == 201
    r = client.post("/api/orgs", json={"name": "same"})
    assert r.status_code == 409
    assert r.json()["detail"] == "An organization with this name already exists"


def test_blank_org_name_is_422(client: TestClient) -> None:
    assert client.post("/api/orgs", json={"name": ""}).status_code == 422


def test_setup_status_needs_the_header(client: TestClient, org: Organization) -> None:  # AC 9
    path = f"/api/orgs/{org.id}"
    missing = client.get(path)
    assert missing.status_code == 400
    assert missing.json()["detail"] == "X-Org-Id header is required"
    unknown = client.get(path, headers={"X-Org-Id": "9999"})
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "Unknown organization: 9999"
    assert client.get(path, headers={"X-Org-Id": "abc"}).status_code == 422  # Review Focus 4


def test_fresh_clone_without_a_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "new"))  # Review Focus 5
    with TestClient(app) as c:
        assert c.get("/api/orgs").json() == []
    assert (tmp_path / "new" / "deal_os.db").is_file()


def test_health_still_answers(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_setup_status_path_must_match_header(client: TestClient, org: Organization) -> None:  # S2
    r = client.get(f"/api/orgs/{org.id + 1}", headers={"X-Org-Id": str(org.id)})
    assert r.status_code == 404


def test_org_name_without_ascii_is_422(client: TestClient) -> None:  # S3
    assert client.post("/api/orgs", json={"name": "Глобал"}).status_code == 422
