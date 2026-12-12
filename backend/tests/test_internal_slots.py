"""Internal slots in the production analysis: the org's own assets placed in safe scenes,
saved with `is_internal`, and kept out of publishing and the budget recovery (#27, Task 5)."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import Organization, ProductionAnalysis
from app.services import internal_assets
from app.services.cache import JsonValue
from app.services.llm import LlmError, ModelClient
from app.services.orgs import create_org
from tests.test_production_analyze import UNSAFE, analyze, script_a
from tests.test_production_graph import FOOD, BatchFake

FESTIVAL = "owned-event-beach-please"
TRACK = "music-sync-placeholder-track"


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.graphs.production.RETRY_DELAY_S", 0.0)


class ScriptAFake:
    """The scene batches go to BatchFake (the food spot in scene 1, scene 5 unsafe); the
    placement call answers festival → 3 and track → 6, or fails."""

    def __init__(self, placements: list[tuple[str, int]], fail: bool = False) -> None:
        self.batches = BatchFake([FOOD], unsafe=UNSAFE)
        self.placements = placements
        self.fail = fail
        self.placement_users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if "own assets" not in system:
            return self.batches.generate(system, user, schema)
        self.placement_users.append(user)
        if self.fail:
            raise LlmError("Gemini returned 500")
        return json.dumps(
            {
                "placements": [
                    {"asset_id": a, "scene_number": n, "reason": "Fits the scene."}
                    for a, n in self.placements
                ]
            }
        )


def placing() -> ScriptAFake:
    return ScriptAFake([(FESTIVAL, 3), (TRACK, 6)])


@pytest.fixture
def grg(conn: sqlite3.Connection) -> Organization:
    """The org whose slug has entries in the shipped internal_assets.yaml."""
    org = create_org(conn, "Global Records Group")
    assert org.slug == "global-records-group"
    return org


def headers(org: Organization) -> dict[str, str]:
    return {"X-Org-Id": str(org.id)}


def run(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
    fake: ScriptAFake,
    pid: int | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    pid = pid if pid is not None else script_a(conn, org)
    return pid, analyze(client, org.id, pid, use_llm, fake)


def test_analysis_includes_internal_slots(
    client: TestClient, conn: sqlite3.Connection, grg: Organization, use_llm: list[ModelClient]
) -> None:
    pid, events = run(client, conn, grg, use_llm, placing())
    place = [e for e in events if e["step"] == "place_internal" and e["status"] == "done"]
    assert [e["detail"] for e in place] == ["2 internal slots placed"]

    analysis = ProductionAnalysis.model_validate(
        client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    )
    assert ProductionAnalysis.model_validate(events[-1]["result"]) == analysis
    internal = {(s.scene_number, s.internal_kind): s for s in analysis.internal_slots}
    assert set(internal) == {(3, "owned_event"), (6, "music_sync")}
    for slot in internal.values():
        assert slot.is_internal and slot.value_eur > 0 and slot.status == "draft"
        assert slot.category == slot.internal_kind
        assert slot.fit_reason == "Fits the scene."
    assert internal[(3, "owned_event")].value_eur == 25000
    assert all(not s.is_internal for s in analysis.slots)
    assert [s.category for s in analysis.slots] == ["food_delivery"]


def test_internal_slots_not_in_budget_recovery_or_publish(
    client: TestClient, conn: sqlite3.Connection, grg: Organization, use_llm: list[ModelClient]
) -> None:
    pid, _ = run(client, conn, grg, use_llm, placing())
    before = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    internal_id = before["internal_slots"][0]["id"]
    approved = client.patch(
        f"/api/slots/{internal_id}", json={"status": "approved"}, headers=headers(grg)
    )
    assert approved.status_code == 200
    published = client.post(f"/api/productions/{pid}/publish", headers=headers(grg)).json()
    assert internal_id not in published["published_slot_ids"]
    after = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    assert after["budget_recovery"] == before["budget_recovery"]
    vault = client.get("/api/vault", params={"status": "approved"}, headers=headers(grg)).json()
    assert internal_id not in [s["id"] for s in vault]


def test_internal_slots_skip_unsafe_scene(
    client: TestClient, conn: sqlite3.Connection, grg: Organization, use_llm: list[ModelClient]
) -> None:
    fake = ScriptAFake([(TRACK, 5), (FESTIVAL, 3)])
    pid, _ = run(client, conn, grg, use_llm, fake)
    (user,) = fake.placement_users
    assert [s["scene_number"] for s in json.loads(user)["scenes"]] == [1, 2, 3, 4, 6, 7]
    analysis = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    assert [s["scene_number"] for s in analysis["internal_slots"]] == [3]


def test_reanalyze_does_not_duplicate_internal_slots(
    client: TestClient, conn: sqlite3.Connection, grg: Organization, use_llm: list[ModelClient]
) -> None:
    pid, _ = run(client, conn, grg, use_llm, placing())
    first = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    kept = first["internal_slots"][0]["id"]
    client.patch(f"/api/slots/{kept}", json={"status": "approved"}, headers=headers(grg))
    run(client, conn, grg, use_llm, placing(), pid)
    second = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    assert len(second["internal_slots"]) == len(first["internal_slots"]) == 2
    assert kept in [s["id"] for s in second["internal_slots"]]


def test_placement_failure_still_saves_sponsor_slots(
    client: TestClient, conn: sqlite3.Connection, grg: Organization, use_llm: list[ModelClient]
) -> None:
    pid, events = run(client, conn, grg, use_llm, ScriptAFake([], fail=True))
    place = [e for e in events if e["step"] == "place_internal" and e["status"] == "done"]
    assert place[0]["detail"].startswith("internal slots skipped: Gemini returned 500")
    assert events[-1]["status"] == "done"
    analysis = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    assert analysis["internal_slots"] == []
    assert [s["category"] for s in analysis["slots"]] == ["food_delivery"]


def test_org_without_assets_gets_no_internal_slots(
    client: TestClient, conn: sqlite3.Connection, org: Organization, use_llm: list[ModelClient]
) -> None:
    fake = placing()
    pid, events = run(client, conn, org, use_llm, fake)
    assert fake.placement_users == []
    assert events[-1]["status"] == "done"
    analysis = client.get(f"/api/productions/{pid}", headers=headers(org)).json()
    assert analysis["internal_slots"] == []


@pytest.mark.parametrize("broken", ["missing", "malformed", "not_a_map"])
def test_bad_internal_assets_file_still_saves_sponsor_slots(
    broken: str,
    client: TestClient,
    conn: sqlite3.Connection,
    grg: Organization,
    use_llm: list[ModelClient],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "internal_assets.yaml"
    if broken == "malformed":
        path.write_text("global-records-group: [unclosed", encoding="utf-8")
    elif broken == "not_a_map":
        path.write_text("- just\n- a list\n", encoding="utf-8")
    monkeypatch.setattr(internal_assets, "INTERNAL_ASSETS_PATH", path)
    fake = placing()
    pid, events = run(client, conn, grg, use_llm, fake)
    place = [e for e in events if e["step"] == "place_internal" and e["status"] == "done"]
    assert place[0]["detail"].startswith("internal slots skipped:")
    assert events[-1]["status"] == "done"
    assert fake.placement_users == []
    analysis = client.get(f"/api/productions/{pid}", headers=headers(grg)).json()
    assert analysis["internal_slots"] == []
    assert [s["category"] for s in analysis["slots"]] == ["food_delivery"]
