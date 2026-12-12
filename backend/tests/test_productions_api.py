import asyncio
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from app.graphs.production import STEPS
from app.models.schemas import (
    CastMemberInput,
    CreatorCreate,
    EntityCreate,
    Organization,
    ProductionAnalysis,
    ProductionRun,
    ProductionSummary,
    ProductionUpdate,
)
from app.services import analysis_runs, pricing, productions
from app.services.llm import ModelClient
from app.services.orgs import add_creator, add_entity, create_org
from tests.production_fixtures import TODAY, add_paid_exposure, seed_food_and_drinks
from tests.test_production_graph import FOOD, BatchFake
from tests.test_rewrites import FakeClaude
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
    conn.execute(
        "UPDATE productions SET created_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (first,)
    )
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


# --- Routes (#116): background runs, list, update, delete --------------------------------


@pytest.fixture
def batch(use_llm: list[ModelClient], use_strong_llm: list[ModelClient]) -> BatchFake:
    """The food-delivery spot in scene 1; rewrites fail, so no Claude answer is needed."""
    fake = BatchFake([FOOD])
    use_llm.append(fake)
    use_strong_llm.append(FakeClaude({}, failing={"Wolt", "Glovo", "Bolt Food", "Uber Eats"}))
    return fake


def summaries(client: TestClient, headers: dict[str, str]) -> list[ProductionSummary]:
    r = client.get("/api/productions", headers=headers)
    assert r.status_code == 200, r.text
    return [ProductionSummary.model_validate(row) for row in r.json()]


def analysis_of(client: TestClient, headers: dict[str, str], pid: int) -> ProductionAnalysis:
    r = client.get(f"/api/productions/{pid}", headers=headers)
    assert r.status_code == 200, r.text
    return ProductionAnalysis.model_validate(r.json())


def upload(client: TestClient, headers: dict[str, str]) -> int:
    r = client.post(
        "/api/productions",
        headers=headers,
        files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
    )
    assert r.status_code == 201, r.text
    return r.json()["production_id"]


def test_a_file_alone_creates_and_analyzes(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
) -> None:
    entity, _ = add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    pid = upload(client, org_headers)

    [row] = summaries(client, org_headers)
    assert row.id == pid
    assert (row.title, row.type, row.type_source) == ("Weekend la mare", "film", "detected")
    assert row.entity_name == entity.name
    assert row.status == "ready", row.error
    assert row.slot_count == 1
    analysis = analysis_of(client, org_headers, pid)
    assert analysis.production.budget_eur is None
    assert analysis.budget_recovery.budget_eur is None
    assert analysis.budget_recovery.percent is None
    assert [(e.step, e.status) for e in analysis.production.run.events] == [
        (step, "done") for step in STEPS
    ]


def test_two_production_companies_leave_the_maker_empty(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
) -> None:
    add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    add_entity(conn, org.id, EntityCreate(name="Studio 2", kind="production_company"))
    upload(client, org_headers)
    [row] = summaries(client, org_headers)
    assert row.entity_name is None


def test_the_list_is_scoped_to_the_organization(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    make_production(conn, org.id, "Ours")
    make_production(conn, other.id, "Theirs")
    assert [p.title for p in summaries(client, org_headers)] == ["Ours"]
    assert [p.title for p in summaries(client, {"X-Org-Id": str(other.id)})] == ["Theirs"]


def test_analyze_again_answers_202_and_runs(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
) -> None:
    pid = make_production(conn, org.id, scenes=False)
    r = client.post(f"/api/productions/{pid}/analyze", headers=org_headers)
    assert r.status_code == 202, r.text
    assert ProductionRun.model_validate(r.json()).status == "analyzing"
    run = analysis_of(client, org_headers, pid).production.run
    assert run.status == "ready", run.error


def test_retry_after_a_restart_runs_the_analysis(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
) -> None:
    pid = make_production(conn, org.id, scenes=False)
    analysis_runs.begin(conn, pid)
    assert analysis_runs.sweep_interrupted_runs(conn) == 1
    run = analysis_of(client, org_headers, pid).production.run
    assert (run.status, run.error) == ("failed", analysis_runs.RESTARTED)
    assert client.post(f"/api/productions/{pid}/analyze", headers=org_headers).status_code == 202
    assert analysis_of(client, org_headers, pid).production.run.status == "ready"


def test_analyze_while_analyzing_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid)
    r = client.post(f"/api/productions/{pid}/analyze", headers=org_headers)
    assert r.status_code == 409

    other = make_production(conn, org.id, "Held in this process")
    assert analysis_runs.claim(other)
    try:
        assert (
            client.post(f"/api/productions/{other}/analyze", headers=org_headers).status_code == 409
        )
    finally:
        analysis_runs.release(other)
    assert analysis_of(client, org_headers, other).production.run.status == "ready"


def test_patch_title_budget_and_entity_do_not_rerun(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    entity, _ = add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    pid = make_production(conn, org.id)
    r = client.patch(
        f"/api/productions/{pid}",
        headers=org_headers,
        json={"title": "Weekend la munte", "budget_eur": 250000, "entity_id": entity.id},
    )
    assert r.status_code == 200, r.text
    production = ProductionAnalysis.model_validate(r.json()).production
    assert (production.title, production.budget_eur) == ("Weekend la munte", 250000)
    assert production.entity_id == entity.id
    # no run: the conftest's NoLlm would have failed it
    run = analysis_of(client, org_headers, pid).production.run
    assert (run.status, run.events) == ("ready", [])


def test_patch_cast_reruns_with_the_cast(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.api.creators.today", lambda: TODAY)
    seed_food_and_drinks(conn, org.id)
    tudor, _ = add_creator(conn, org.id, CreatorCreate(name="Tudor Pavel"))
    add_paid_exposure(conn, tudor.id, "Wolt", "food_delivery", "2026-12-09T18:00:00")
    pid = upload(client, org_headers)
    [before] = analysis_of(client, org_headers, pid).slots
    assert before.blocked_brands == []

    r = client.patch(
        f"/api/productions/{pid}",
        headers=org_headers,
        json={"cast": [{"creator_id": tudor.id, "character": "TUDOR"}]},
    )
    assert r.status_code == 200, r.text
    analysis = analysis_of(client, org_headers, pid)
    assert analysis.production.run.status == "ready", analysis.production.run.error
    assert [m.creator_id for m in analysis.production.cast] == [tudor.id]
    [after] = analysis.slots
    assert after.id == before.id
    assert {b.brand for b in after.blocked_brands} == {"Glovo", "Bolt Food", "Uber Eats"}


def test_patch_type_or_cast_while_analyzing_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid)
    url = f"/api/productions/{pid}"
    assert client.patch(url, headers=org_headers, json={"type": "youtube_show"}).status_code == 409
    assert client.patch(url, headers=org_headers, json={"cast": []}).status_code == 409
    r = client.patch(url, headers=org_headers, json={"title": "Renamed while it runs"})
    assert r.status_code == 200, r.text
    production = productions.get_production(conn, org.id, pid)
    assert production is not None
    assert (production.title, production.type) == ("Renamed while it runs", "film")


def test_patch_null_budget_clears_it_and_zero_is_422(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    url = f"/api/productions/{pid}"
    assert client.patch(url, headers=org_headers, json={"budget_eur": 1000}).status_code == 200
    r = client.patch(url, headers=org_headers, json={"budget_eur": None})
    assert r.status_code == 200, r.text
    assert ProductionAnalysis.model_validate(r.json()).production.budget_eur is None
    assert client.patch(url, headers=org_headers, json={"budget_eur": 0}).status_code == 422
    assert client.patch(url, headers=org_headers, json={"title": "  "}).status_code == 422


def test_patch_dismissed_cast_is_read_back(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    r = client.patch(
        f"/api/productions/{pid}", headers=org_headers, json={"dismissed_cast": [9, 4]}
    )
    assert r.status_code == 200, r.text
    assert ProductionAnalysis.model_validate(r.json()).production.dismissed_cast == [4, 9]
    run = analysis_of(client, org_headers, pid).production.run
    assert (run.status, run.events) == ("ready", [])


def test_delete_and_its_two_refusals(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    held = make_production(conn, org.id, "Held")
    put_slot(conn, held, "published", 6000)
    running = make_production(conn, org.id, "Running")
    analysis_runs.begin(conn, running)
    free = make_production(conn, org.id, "Free")
    put_slot(conn, free, "draft", 6000)

    r = client.delete(f"/api/productions/{held}", headers=org_headers)
    assert r.status_code == 409
    assert r.json()["detail"] == "A slot of this script is published, reserved or sold"
    assert client.delete(f"/api/productions/{running}", headers=org_headers).status_code == 409
    assert client.delete(f"/api/productions/{free}", headers=org_headers).status_code == 204
    assert client.get(f"/api/productions/{free}", headers=org_headers).status_code == 404
    assert {p.title for p in summaries(client, org_headers)} == {"Held", "Running"}
    left = conn.execute(
        "SELECT COUNT(*) FROM placement_slots WHERE production_id = ?", (free,)
    ).fetchone()[0]
    assert left == 0


def test_another_organizations_production_is_404_on_every_route(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    pid = make_production(conn, org.id)
    other = create_org(conn, "Other Org")
    headers = {"X-Org-Id": str(other.id)}
    url = f"/api/productions/{pid}"
    assert client.get(url, headers=headers).status_code == 404
    assert client.patch(url, headers=headers, json={"title": "Mine now"}).status_code == 404
    assert client.patch(url, headers=headers, json={"type": "youtube_show"}).status_code == 404
    assert client.post(f"{url}/analyze", headers=headers).status_code == 404
    assert client.delete(url, headers=headers).status_code == 404
    production = productions.get_production(conn, org.id, pid)
    assert production is not None and production.title == "Weekend la mare"


# --- A run that never finishes, Retry, and what a run locks (#120 review) ----------------


def age_the_run(conn: sqlite3.Connection, pid: int) -> None:
    old = (datetime.now(UTC) - timedelta(seconds=analysis_runs.STALL_AFTER_S + 5)).isoformat()
    conn.execute("UPDATE productions SET analysis_started_at = ? WHERE id = ?", (old, pid))
    conn.commit()


def test_a_run_that_never_finished_is_failed_and_frees_its_claim(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    batch: BatchFake,
) -> None:
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid)
    assert analysis_runs.claim(pid)  # held, and its task will never run
    assert client.delete(f"/api/productions/{pid}", headers=org_headers).status_code == 409
    age_the_run(conn, pid)
    [row] = summaries(client, org_headers)
    assert (row.status, row.error) == ("failed", analysis_runs.STALLED)
    assert client.post(f"/api/productions/{pid}/analyze", headers=org_headers).status_code == 202
    assert analysis_of(client, org_headers, pid).production.run.status == "ready"


def test_a_stalled_run_does_not_block_remove(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid)
    assert analysis_runs.claim(pid)
    age_the_run(conn, pid)
    assert client.delete(f"/api/productions/{pid}", headers=org_headers).status_code == 204


def test_a_run_that_cannot_be_scheduled_is_failed(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("no task queue")

    monkeypatch.setattr(BackgroundTasks, "add_task", refuse)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/productions",
            headers=org_headers,
            files={"file": ("script_a.txt", SCRIPT_A, "text/plain")},
        )
    [row] = summaries(client, org_headers)
    assert row.status == "failed"
    assert analysis_runs.claim(row.id)  # the claim was released
    analysis_runs.release(row.id)
    assert client.delete(f"/api/productions/{row.id}", headers=org_headers).status_code == 204


def test_retry_after_a_failed_rerun_refreshes_approved_slots(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bool] = []

    async def spy(org_id: int, production_id: int, **kwargs: Any) -> None:
        seen.append(kwargs["refresh_approved"])
        analysis_runs.release(production_id)

    monkeypatch.setattr(analysis_runs, "run_production", spy)
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid, refresh_approved=True)  # a cast or type change started it
    analysis_runs.sweep_interrupted_runs(conn)  # ... and a restart cut it off
    assert client.post(f"/api/productions/{pid}/analyze", headers=org_headers).status_code == 202
    assert seen == [True]
    # A run that ended `ready` has done its refresh: the next one does not repeat it.
    conn.execute(
        "UPDATE productions SET analysis_status = 'ready', analysis_refresh = 0 WHERE id = ?",
        (pid,),
    )
    conn.commit()
    assert client.post(f"/api/productions/{pid}/analyze", headers=org_headers).status_code == 202
    assert seen == [True, False]


def test_a_finished_rerun_clears_the_refresh_flag(
    conn: sqlite3.Connection, org: Organization, batch: BatchFake
) -> None:
    pid = make_production(conn, org.id)
    analysis_runs.begin(conn, pid, refresh_approved=True)
    assert analysis_runs.refresh_pending(conn, pid)
    assert analysis_runs.claim(pid)
    asyncio.run(
        analysis_runs.run_production(
            org.id, pid, client=batch, strong=None, today=TODAY, media_base="http://testserver/"
        )
    )
    assert not analysis_runs.refresh_pending(conn, pid)


def test_publish_and_slot_edits_are_409_while_a_run_is_going(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    slot = put_slot(conn, pid, "approved", 6000)
    draft = put_slot(conn, pid, "draft", 6000, category="drinks")
    analysis_runs.begin(conn, pid)
    assert client.post(f"/api/productions/{pid}/publish", headers=org_headers).status_code == 409
    for body in ({"status": "approved"}, {"value_eur": 100}, {"status": "rejected"}):
        r = client.patch(f"/api/slots/{draft}", headers=org_headers, json=body)
        assert r.status_code == 409, body
    status = conn.execute("SELECT status FROM placement_slots WHERE id = ?", (slot,)).fetchone()[0]
    assert status == "approved"

    conn.execute("UPDATE productions SET analysis_status = 'ready' WHERE id = ?", (pid,))
    conn.commit()
    r = client.patch(f"/api/slots/{draft}", headers=org_headers, json={"status": "approved"})
    assert r.status_code == 200, r.text
    published = client.post(f"/api/productions/{pid}/publish", headers=org_headers)
    assert published.status_code == 200
    assert published.json()["published_slot_ids"] == [slot, draft]


def test_publish_is_409_while_the_run_lock_is_held(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = make_production(conn, org.id)
    put_slot(conn, pid, "approved", 6000)
    assert analysis_runs.claim(pid)
    try:
        assert (
            client.post(f"/api/productions/{pid}/publish", headers=org_headers).status_code == 409
        )
    finally:
        analysis_runs.release(pid)
    assert client.post(f"/api/productions/{pid}/publish", headers=org_headers).status_code == 200
