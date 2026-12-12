"""`POST /api/productions/{id}/analyze` and `GET /api/productions/{id}` (#25, AC 1)."""

import asyncio
import sqlite3
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.graphs import production as production_graph
from app.graphs.events import RUN_TIMEOUT_S
from app.graphs.production import STEPS, run_analyze
from app.models.schemas import (
    CastMemberInput,
    CreatorCreate,
    Organization,
    ProductionAnalysis,
    ProductionAnalyzeEvent,
    SceneRewrite,
)
from app.services.cache import JsonValue
from app.services.llm import LlmError, ModelClient
from app.services.orgs import add_creator, create_org
from app.services.productions import create_production
from app.services.slots import production_slots
from tests.production_fixtures import TODAY, add_paid_exposure, seed_food_and_drinks
from tests.test_production_graph import FOOD, SCRIPT_A, BatchFake
from tests.test_rewrites import FakeClaude
from tests.test_sse import read_events

UNSAFE = {5: "Drunk driving"}


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.graphs.production.RETRY_DELAY_S", 0.0)


def fake() -> BatchFake:
    """Script A splits by regex (no call); the batches answer with the food-delivery spot in
    scene 1 and an unsafe verdict for scene 5."""
    return BatchFake([FOOD], unsafe=UNSAFE)


def script_a(conn: sqlite3.Connection, org: Organization) -> int:
    tudor, _ = add_creator(conn, org.id, CreatorCreate(name="Tudor Pavel"))
    conn.execute("UPDATE creators SET median_views_10 = 129937 WHERE id = ?", (tudor.id,))
    conn.commit()
    return create_production(
        conn,
        org.id,
        title="Weekend la mare",
        type="film",
        budget_eur=250000,
        entity_id=None,
        cast=[CastMemberInput(creator_id=tudor.id, character="TUDOR")],
        raw_text=SCRIPT_A,
    )


def analyze(
    client: TestClient, org_id: int, production_id: int, llm: list[ModelClient], answer: ModelClient
) -> list[dict[str, Any]]:
    llm.append(answer)
    with client.stream(
        "POST", f"/api/productions/{production_id}/analyze", headers={"X-Org-Id": str(org_id)}
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return read_events(r)


def test_analyze_streams_steps_and_full_analysis(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    pid = script_a(conn, org)
    events = analyze(client, org.id, pid, use_llm, fake())

    assert [(e["step"], e["status"]) for e in events] == [
        (name, status) for name in STEPS for status in ("running", "done")
    ]
    assert all(e["detail"] for e in events)
    assert all(e["result_id"] is None and e.get("result") is None for e in events[:-1])
    last = ProductionAnalyzeEvent.model_validate(events[-1])
    assert last.result_id == pid and last.result is not None
    result = last.result
    assert result.production.title == "Weekend la mare"
    assert [m.name for m in result.production.cast] == ["Tudor Pavel"]
    assert len(result.scenes) == 7
    assert result.scenes[4].safety_flag and not result.scenes[0].safety_flag
    [slot] = result.slots
    assert (slot.scene_number, slot.category, slot.status) == (1, "food_delivery", "draft")
    assert slot.value_eur > 0
    assert result.internal_slots == []


def test_get_production_matches_analysis(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    pid = script_a(conn, org)
    events = analyze(client, org.id, pid, use_llm, fake())
    r = client.get(f"/api/productions/{pid}", headers=org_headers)
    assert r.status_code == 200
    assert ProductionAnalysis.model_validate(r.json()) == ProductionAnalysis.model_validate(
        events[-1]["result"]
    )


def test_get_production_before_analyze(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    pid = script_a(conn, org)
    r = client.get(f"/api/productions/{pid}", headers=org_headers)
    assert r.status_code == 200
    analysis = ProductionAnalysis.model_validate(r.json())
    assert analysis.scenes == [] and analysis.slots == []
    assert analysis.budget_recovery.covered_eur == 0
    assert analysis.budget_recovery.budget_eur == 250000


def test_get_production_other_org_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    pid = script_a(conn, org)
    other = create_org(conn, "Other Org")
    r = client.get(f"/api/productions/{pid}", headers={"X-Org-Id": str(other.id)})
    assert r.status_code == 404
    assert client.get("/api/productions/999", headers={"X-Org-Id": str(org.id)}).status_code == 404


def test_analyze_other_org_404(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    pid = script_a(conn, org)
    other = create_org(conn, "Other Org")
    use_llm.append(fake())
    r = client.post(f"/api/productions/{pid}/analyze", headers={"X-Org-Id": str(other.id)})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert production_slots(conn, pid, "http://testserver/") == []


def collect(org_id: int, pid: int, cancelled: threading.Event) -> list[ProductionAnalyzeEvent]:
    async def run() -> list[ProductionAnalyzeEvent]:
        return [
            e
            async for e in run_analyze(
                org_id, pid, client=fake(), media_base="http://testserver/", cancelled=cancelled
            )
        ]

    return asyncio.run(run())


def test_analyze_cancelled_saves_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    pid = script_a(conn, org)
    cancelled = threading.Event()
    cancelled.set()  # the stream already ended when save_slots runs

    events = collect(org.id, pid, cancelled)

    assert (events[-1].step, events[-1].status) == ("save_slots", "error")
    assert all(e.result is None and e.result_id is None for e in events)
    assert production_slots(conn, pid, "http://testserver/") == []
    row = conn.execute("SELECT scenes_json FROM productions WHERE id = ?", (pid,)).fetchone()
    assert row["scenes_json"] is None


def test_analyze_step_error_streams_error(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    pid = script_a(conn, org)
    failing = fake()
    failing.fail_calls = 100  # every batch fails: detection raises
    events = analyze(client, org.id, pid, use_llm, failing)

    last = events[-1]
    assert (last["step"], last["status"]) == ("detect_opportunities", "error")
    assert last["detail"]
    assert production_slots(conn, pid, "http://testserver/") == []


def test_analyze_read_back_failure_streams_error(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure reading the saved analysis back still ends the stream with an error event."""

    def broken(*args: object) -> None:
        raise IndexError("No item with that key")

    monkeypatch.setattr("app.graphs.production.get_analysis", broken)
    pid = script_a(conn, org)
    events = analyze(client, org.id, pid, use_llm, fake())

    last = events[-1]
    assert (last["step"], last["status"]) == ("save_slots", "error")
    assert last["detail"] == "No item with that key"
    assert last.get("result") is None


def test_analyze_returns_conflicts_sponsors_rewrites(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
    use_strong_llm: list[ModelClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#26: a cast member's paid Wolt post blocks Wolt's rivals on the food-delivery slot,
    Wolt is proposed first as the affinity brand, and the slot gets a Before / After rewrite."""
    monkeypatch.setattr("app.api.creators.today", lambda: TODAY)
    seed_food_and_drinks(conn, org.id)
    pid = script_a(conn, org)
    [tudor] = [r["id"] for r in conn.execute("SELECT id FROM creators WHERE name = 'Tudor Pavel'")]
    wolt = add_paid_exposure(
        conn,
        tudor,
        "Wolt",
        "food_delivery",
        "2026-12-09T18:00:00",
        post_url="https://www.tiktok.com/@tudor/video/wolt",
    )
    answer = SceneRewrite(
        original_lines=["TUDOR", "Am comandat mic dejun din aplicație."],
        subtle_lines=["TUDOR", "Am comandat mic dejun."],
        hero_lines=["TUDOR", "Am comandat mic dejun din Wolt."],
    )
    claude = FakeClaude({"Wolt": answer})
    use_strong_llm.append(claude)

    events = analyze(client, org.id, pid, use_llm, fake())

    steps = [e["step"] for e in events if e["status"] == "done"]
    assert steps == list(STEPS)
    assert {"cast_conflict_check", "sponsor_match", "generate_rewrites"} <= set(steps)
    details = {e["step"]: e["detail"] for e in events if e["status"] == "done"}
    assert details["cast_conflict_check"] == (
        "1 conflict: Glovo, Bolt Food, Uber Eats blocked in food_delivery"
    )
    assert details["generate_rewrites"] == "1 rewrite, 0 rejected"
    result = ProductionAnalyzeEvent.model_validate(events[-1]).result
    assert result is not None
    [slot] = result.slots
    assert {b.brand for b in slot.blocked_brands} == {"Glovo", "Bolt Food", "Uber Eats"}
    for blocked in slot.blocked_brands:
        assert blocked.exposure is not None and blocked.exposure.id == wolt
        assert blocked.exposure.post_url == "https://www.tiktok.com/@tudor/video/wolt"
    assert slot.suggested_brands[0].brand == "Wolt" and slot.suggested_brands[0].is_affinity
    assert slot.rewrite == answer
    assert len(claude.calls) == 1

    r = client.get(f"/api/productions/{pid}", headers=org_headers)
    [read] = ProductionAnalysis.model_validate(r.json()).slots
    assert read.blocked_brands == slot.blocked_brands
    assert read.suggested_brands == slot.suggested_brands
    assert read.rewrite == answer


def test_analyze_passes_its_own_timeout(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I5: a full-length script gets ANALYZE_TIMEOUT_S, not the 60 s of a brief run."""
    seen: list[float | None] = []
    real = production_graph.stream_events

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("timeout_s"))
        return real(*args, **kwargs)

    monkeypatch.setattr(production_graph, "stream_events", spy)
    pid = script_a(conn, org)
    collect(org.id, pid, threading.Event())
    assert seen == [production_graph.ANALYZE_TIMEOUT_S]
    assert production_graph.ANALYZE_TIMEOUT_S > RUN_TIMEOUT_S


def test_analyze_failed_batch_ends_in_error_and_keeps_drafts(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    """I3: a re-run where one batch fails saves the rest, keeps the old drafts of the failed
    scenes and does not end as `done`."""
    pid = script_a(conn, org)
    events = analyze(client, org.id, pid, use_llm, fake())
    assert events[-1]["status"] == "done"
    before = {
        (s.scene_number, s.category): s.id
        for s in production_slots(conn, pid, "http://testserver/")
    }
    assert before

    class FoodBatchFails(BatchFake):
        @property
        def model_id(self) -> str:
            return "fake-2"  # a new cache key: the first run's answers are not reused

        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            if user.startswith("SCENE 1:"):
                raise LlmError("Gemini returned 500")
            return super().generate(system, user, schema)

    events = analyze(client, org.id, pid, use_llm, FoodBatchFails([FOOD], unsafe=UNSAFE))

    detect = [e for e in events if e["step"] == "detect_opportunities" and e["status"] == "done"]
    assert "scenes not checked" in detect[0]["detail"]
    last = events[-1]
    assert (last["step"], last["status"]) == ("save_slots", "error")
    assert "scenes 1, 2, 3, 4" in last["detail"]
    assert {
        (s.scene_number, s.category): s.id
        for s in production_slots(conn, pid, "http://testserver/")
    } == before


def test_reanalysis_updates_conflicts_and_rewrite_in_place(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
    use_strong_llm: list[ModelClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#26 on #25's in-place update: a draft slot that comes back keeps its ID and gets the new
    blocked brands, sponsors and rewrite."""
    monkeypatch.setattr("app.api.creators.today", lambda: TODAY)
    seed_food_and_drinks(conn, org.id)
    pid = script_a(conn, org)
    use_strong_llm.append(FakeClaude({}, failing={"Bolt Food", "Glovo", "Wolt", "Uber Eats"}))
    analyze(client, org.id, pid, use_llm, fake())
    [first] = production_slots(conn, pid, "http://testserver/")
    assert first.blocked_brands == [] and first.rewrite is None
    assert (
        first.suggested_brands[0].brand == "Bolt Food" and not first.suggested_brands[0].is_affinity
    )

    [tudor] = [r["id"] for r in conn.execute("SELECT id FROM creators WHERE name = 'Tudor Pavel'")]
    add_paid_exposure(conn, tudor, "Wolt", "food_delivery", "2026-12-09T18:00:00")
    answer = SceneRewrite(
        original_lines=["TUDOR", "Am comandat mic dejun din aplicație."],
        subtle_lines=["TUDOR", "Am comandat mic dejun."],
        hero_lines=["TUDOR", "Am comandat mic dejun din Wolt."],
    )
    use_strong_llm.append(FakeClaude({"Wolt": answer}))
    analyze(client, org.id, pid, use_llm, fake())

    [second] = production_slots(conn, pid, "http://testserver/")
    assert second.id == first.id
    assert {b.brand for b in second.blocked_brands} == {"Glovo", "Bolt Food", "Uber Eats"}
    assert second.suggested_brands[0].brand == "Wolt"
    assert second.rewrite == answer
