import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import (
    CastMemberInput,
    CreatorCreate,
    EntityCreate,
    Organization,
    ProductionUpdate,
)
from app.services import pricing, productions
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


# --- Service level (#116): list, update, delete ----------------------------------------


def make_production(
    conn: sqlite3.Connection,
    org_id: int,
    title: str = "Weekend la mare",
    *,
    scenes: bool = True,
    status: str = "ready",
    events: list[dict[str, object]] | None = None,
    error: str | None = None,
) -> int:
    production_id = productions.create_production(
        conn,
        org_id,
        title=title,
        type="film",
        budget_eur=None,
        entity_id=None,
        cast=[],
        raw_text=SCRIPT_A.decode("utf-8"),
    )
    conn.execute(
        "UPDATE productions SET scenes_json = ?, analysis_status = ?, analysis_events_json = ?,"
        " analysis_error = ? WHERE id = ?",
        ("[]" if scenes else None, status, json.dumps(events or []), error, production_id),
    )
    conn.commit()
    return production_id


def put_slot(
    conn: sqlite3.Connection,
    production_id: int,
    status: str,
    value: float,
    *,
    internal: bool = False,
    category: str = "food",
) -> int:
    cur = conn.execute(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " value_eur, status, is_internal) VALUES (?, 1, 'INT. KITCHEN - DAY', ?, ?, ?, ?)",
        (production_id, category, value, status, int(internal)),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def test_a_production_never_analyzed_reads_as_failed_until_it_has_scenes(
    conn: sqlite3.Connection, org: Organization
) -> None:
    production_id = make_production(conn, org.id, scenes=False)
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None
    assert production.run.status == "failed"
    assert production.run.error == productions.NEVER_RAN
    assert production.budget_eur is None
    conn.execute("UPDATE productions SET scenes_json = '[]' WHERE id = ?", (production_id,))
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None and production.run.status == "ready"
    assert production.run.error is None


def test_the_list_is_newest_first_and_scoped_to_the_organization(
    conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other Org")
    first = make_production(conn, org.id, "First")
    make_production(conn, other.id, "Theirs")
    second = make_production(conn, org.id, "Second")
    conn.execute("UPDATE productions SET created_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (first,))
    conn.commit()
    assert [p.id for p in productions.list_productions(conn, org.id)] == [second, first]


def test_the_list_counts_sponsor_slots_that_are_not_rejected(
    conn: sqlite3.Connection, org: Organization
) -> None:
    production_id = make_production(conn, org.id)
    put_slot(conn, production_id, "draft", 24000.10)
    put_slot(conn, production_id, "draft", 12000.20)
    put_slot(conn, production_id, "approved", 6000)
    put_slot(conn, production_id, "rejected", 9000)
    put_slot(conn, production_id, "draft", 500, internal=True, category="music_sync")
    [summary] = productions.list_productions(conn, org.id)
    assert summary.status == "ready"
    assert summary.slot_count == 3
    assert summary.draft_slots == 2
    assert summary.slots_value_eur == pricing.offer_total([24000.10, 12000.20, 6000])
    assert summary.step is None and summary.step_count == 8
    assert summary.removable is True


def test_the_list_names_the_running_and_the_failed_step(
    conn: sqlite3.Connection, org: Organization
) -> None:
    running = make_production(
        conn,
        org.id,
        "Running",
        scenes=False,
        status="analyzing",
        events=[
            {"step": "split_scenes", "status": "done", "detail": "7 scenes"},
            {"step": "detect_opportunities", "status": "running", "detail": "…"},
        ],
    )
    failed = make_production(
        conn,
        org.id,
        "Failed",
        status="failed",
        events=[{"step": "price_slots", "status": "error", "detail": "boom"}],
        error="boom",
    )
    by_id = {p.id: p for p in productions.list_productions(conn, org.id)}
    assert (by_id[running].step, by_id[running].step_number) == ("detect_opportunities", 2)
    assert by_id[running].removable is False
    assert (by_id[failed].step, by_id[failed].step_number) == ("price_slots", 3)
    assert by_id[failed].error == "boom"
    assert by_id[failed].removable is True


def test_a_held_slot_makes_the_production_not_removable(
    conn: sqlite3.Connection, org: Organization
) -> None:
    production_id = make_production(conn, org.id)
    put_slot(conn, production_id, "published", 6000)
    [summary] = productions.list_productions(conn, org.id)
    assert summary.removable is False
    with pytest.raises(productions.ProductionHeld):
        productions.delete_production(conn, org.id, production_id)
    assert count_productions(conn) == 1


def test_delete_removes_the_production_and_its_slots(
    conn: sqlite3.Connection, org: Organization
) -> None:
    production_id = make_production(conn, org.id)
    put_slot(conn, production_id, "draft", 6000)
    put_slot(conn, production_id, "approved", 6000)
    productions.delete_production(conn, org.id, production_id)
    assert count_productions(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM placement_slots").fetchone()[0] == 0


def test_update_applies_only_the_fields_sent(conn: sqlite3.Connection, org: Organization) -> None:
    entity, _ = add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    production_id = make_production(conn, org.id)
    conn.execute("UPDATE productions SET entity_id = ? WHERE id = ?", (entity.id, production_id))
    conn.commit()
    changed = productions.update_production(
        conn, org.id, production_id, ProductionUpdate(title=" New title ", budget_eur=250000)
    )
    assert changed is False
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None
    assert (production.title, production.budget_eur) == ("New title", 250000)
    assert production.entity_id == entity.id
    productions.update_production(
        conn, org.id, production_id, ProductionUpdate(budget_eur=None, entity_id=None)
    )
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None
    assert production.budget_eur is None and production.entity_id is None


def test_update_type_is_the_users_and_reports_a_change(
    conn: sqlite3.Connection, org: Organization
) -> None:
    production_id = make_production(conn, org.id)
    conn.execute("UPDATE productions SET type_source = 'detected' WHERE id = ?", (production_id,))
    conn.commit()
    same = productions.update_production(conn, org.id, production_id, ProductionUpdate(type="film"))
    assert same is False
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None and production.type_source == "user"
    other = ProductionUpdate(type="youtube_show")
    assert productions.update_production(conn, org.id, production_id, other) is True


def test_update_cast_reports_a_change_only_when_it_differs(
    conn: sqlite3.Connection, org: Organization
) -> None:
    anda, _ = add_creator(conn, org.id, CreatorCreate(name="Ana"))
    production_id = make_production(conn, org.id)
    cast = [CastMemberInput(creator_id=anda.id, character="ANDA")]
    assert productions.update_production(conn, org.id, production_id, ProductionUpdate(cast=cast))
    again = ProductionUpdate(cast=cast)
    assert productions.update_production(conn, org.id, production_id, again) is False
    dismissed = ProductionUpdate(dismissed_cast=[anda.id, anda.id])
    assert productions.update_production(conn, org.id, production_id, dismissed) is False
    row = conn.execute(
        "SELECT cast_dismissed_json FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    assert json.loads(row[0]) == [anda.id]


@pytest.mark.parametrize(
    "update",
    [
        ProductionUpdate(title="  "),
        ProductionUpdate(budget_eur=0),
        ProductionUpdate(budget_eur=-5),
        ProductionUpdate(entity_id=999),
        ProductionUpdate(title="Kept?", cast=[CastMemberInput(creator_id=999)]),
    ],
)
def test_update_refuses_bad_values_and_changes_nothing(
    conn: sqlite3.Connection, org: Organization, update: ProductionUpdate
) -> None:
    production_id = make_production(conn, org.id)
    with pytest.raises(ValueError):
        productions.update_production(conn, org.id, production_id, update)
    production = productions.get_production(conn, org.id, production_id)
    assert production is not None
    assert production.title == "Weekend la mare" and production.cast == []
