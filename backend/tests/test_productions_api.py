import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import CreatorCreate, EntityCreate, Organization
from app.services.orgs import add_creator, add_entity, create_org
from tests.test_scenes import make_pdf

SCRIPT_A = (Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt").read_bytes()


def form(entity_id: int | None, cast: list[dict[str, object]]) -> dict[str, str]:
    data = {
        "title": "Weekend la mare",
        "type": "film",
        "budget_eur": "250000",
        "cast": json.dumps(cast),
    }
    if entity_id is not None:
        data["entity_id"] = str(entity_id)
    return data


def count_productions(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM productions").fetchone()[0]


def test_create_production_from_text_file(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    entity, _ = add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    anda, _ = add_creator(conn, org.id, CreatorCreate(name="Ana"))
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=form(entity.id, [{"creator_id": anda.id, "character": "ANDA"}]),
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert response.status_code == 201, response.text
    production_id = response.json()["production_id"]
    row = conn.execute("SELECT * FROM productions WHERE id = ?", (production_id,)).fetchone()
    assert row["org_id"] == org.id
    assert row["entity_id"] == entity.id
    assert row["title"] == "Weekend la mare"
    assert row["type"] == "film"
    assert row["budget_eur"] == 250000
    assert row["raw_text"] == SCRIPT_A.decode("utf-8")
    assert json.loads(row["cast_json"]) == [{"creator_id": anda.id, "character": "ANDA"}]
    assert row["created_at"].endswith("+00:00")


def test_create_production_from_pdf(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=form(None, []),
        files={"file": ("script.pdf", make_pdf("1. INT. ROOM - DAY\nHello."), "application/pdf")},
    )
    assert response.status_code == 201, response.text
    row = conn.execute(
        "SELECT raw_text, entity_id FROM productions WHERE id = ?",
        (response.json()["production_id"],),
    ).fetchone()
    assert "INT. ROOM" in row["raw_text"]
    assert row["entity_id"] is None


def test_create_production_rejects_foreign_creator(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    stranger, _ = add_creator(conn, other.id, CreatorCreate(name="Stranger"))
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=form(None, [{"creator_id": stranger.id, "character": "ANDA"}]),
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert response.status_code == 422
    assert count_productions(conn) == 0


def test_create_production_rejects_foreign_entity(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    entity, _ = add_entity(conn, other.id, EntityCreate(name="Theirs", kind="label"))
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=form(entity.id, []),
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert response.status_code == 422
    assert count_productions(conn) == 0


def test_create_production_rejects_bad_cast_json(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    data = form(None, []) | {"cast": "[{oops"}
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=data,
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert response.status_code == 422
    assert count_productions(conn) == 0


def test_create_production_rejects_binary_file(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/productions",
        headers=org_headers,
        data=form(None, []),
        files={"file": ("x.bin", b"\xff\xfe\x00garbage", "application/octet-stream")},
    )
    assert response.status_code == 415
    assert count_productions(conn) == 0


def test_create_production_requires_org(client: TestClient, conn: sqlite3.Connection) -> None:
    response = client.post(
        "/api/productions",
        data=form(None, []),
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert response.status_code == 400
    assert count_productions(conn) == 0


@pytest.mark.parametrize("budget", ["nan", "inf", "-inf", "0", "-5"])
def test_create_production_rejects_bad_budget(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str], budget: str
) -> None:
    data = form(None, []) | {"budget_eur": budget}
    response = client.post(
        "/api/productions",
        data=data,
        files={"file": ("a.txt", SCRIPT_A, "text/plain")},
        headers=org_headers,
    )
    assert response.status_code == 422
    assert count_productions(conn) == 0
