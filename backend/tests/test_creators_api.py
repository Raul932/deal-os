import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.models.schemas import CreatorCreate, Organization
from app.services.content import IngestedPost, upsert_content_items
from app.services.creators import local_day
from app.services.ledger import detect_creator
from app.services.orgs import add_creator, create_org
from tests.test_contract import fixture_as_json
from tests.test_ledger import seed_sponsors, tiktok_post, transport

PAID_DAY = date(2026, 12, 1)


@dataclass
class World:
    org_a: Organization
    org_b: Organization
    selly: int
    watcher: int
    other: int
    paid_item: int


def _post(external_id: str, day: date) -> IngestedPost:
    return tiktok_post(external_id, "o zi obișnuită", posted_at=f"{day.isoformat()}T10:00:00+00:00")


@pytest.fixture
def world(conn: sqlite3.Connection, org: Organization) -> World:
    seed_sponsors(conn, org.id)
    selly, _ = add_creator(conn, org.id, CreatorCreate(name="Selly"))
    watcher, _ = add_creator(conn, org.id, CreatorCreate(name="Watcher", is_roster=False))
    upsert_content_items(
        conn,
        selly.id,
        [
            tiktok_post("paid", "Comandă pe Glovo #ad", posted_at="2026-12-01T10:00:00+00:00"),
            _post("p2", PAID_DAY - timedelta(days=7)),
            _post("p3", PAID_DAY - timedelta(days=14)),
        ],
    )
    detect_creator(conn, org.id, selly.id, http=transport()[0])
    paid_item = conn.execute("SELECT id FROM content_items WHERE external_id = 'paid'").fetchone()
    org_b = create_org(conn, "Org B")
    other, _ = add_creator(conn, org_b.id, CreatorCreate(name="Elsewhere"))
    return World(org, org_b, selly.id, watcher.id, other.id, paid_item["id"])


def _today(monkeypatch: pytest.MonkeyPatch, day: date) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: day)


def _h(org: Organization) -> dict[str, str]:
    return {"X-Org-Id": str(org.id)}


def test_list_is_org_scoped(client: TestClient, world: World) -> None:  # AC 5
    a = client.get("/api/creators", headers=_h(world.org_a))
    b = client.get("/api/creators", headers=_h(world.org_b))
    assert a.status_code == b.status_code == 200
    assert [c["name"] for c in a.json()] == ["Selly", "Watcher"]
    assert [c["name"] for c in b.json()] == ["Elsewhere"]
    assert a.json() != fixture_as_json("creators")


def test_is_roster_filter(client: TestClient, world: World) -> None:
    r = client.get("/api/creators", params={"is_roster": "false"}, headers=_h(world.org_a))
    assert [c["id"] for c in r.json()] == [world.watcher]


def test_summary_counts(client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _today(monkeypatch, PAID_DAY + timedelta(days=10))
    [selly, _] = client.get("/api/creators", headers=_h(world.org_a)).json()
    assert (selly["paid_exposures_count"], selly["active_cooldowns_count"]) == (1, 1)
    _today(monkeypatch, PAID_DAY + timedelta(days=61))
    [selly, _] = client.get("/api/creators", headers=_h(world.org_a)).json()
    assert (selly["paid_exposures_count"], selly["active_cooldowns_count"]) == (1, 0)


def test_profile_returns_exposure_with_evidence(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:  # AC 4, offline
    _today(monkeypatch, PAID_DAY + timedelta(days=10))
    r = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a))
    assert r.status_code == 200, r.text
    profile = r.json()
    [exposure] = profile["exposures"]
    assert exposure["brand"] == "Glovo"
    assert exposure["platform"] == "tiktok"
    assert exposure["post_url"] == "https://www.tiktok.com/@selly/video/paid"
    assert exposure["evidence_url"] == exposure["post_url"]
    assert exposure["external_id"] == "paid"
    assert "Glovo" in exposure["matched_text"]
    assert exposure["evidence_frame_url"] == ("http://testserver/media/frames/tiktok-paid.jpg")
    [cooldown] = profile["cooldowns"]
    assert (cooldown["brand"], cooldown["days_left"]) == ("Glovo", 50)
    assert cooldown["exposure_id"] == exposure["id"]
    assert profile["estimated_audience"] is None
    assert profile["verified_audience"] is None


def test_profile_metrics(client: TestClient, world: World) -> None:
    metrics = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()["metrics"]
    assert metrics["content_items_count"] == 3
    assert metrics["posts_per_week"] == 1.0
    watcher = client.get(f"/api/creators/{world.watcher}", headers=_h(world.org_a)).json()
    assert watcher["metrics"] == {
        "median_views_10": None,
        "comments_to_views": None,
        "posts_per_week": None,
        "content_items_count": 0,
    }
    assert watcher["exposures"] == watcher["cooldowns"] == []


def test_other_org_creator_is_404(client: TestClient, world: World) -> None:
    r = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_b))
    assert r.status_code == 404
    assert r.json()["detail"] == "Creator not found"


def test_cooldown_day_is_the_local_day() -> None:  # S4
    bucharest = timezone(timedelta(hours=2))
    assert local_day("2026-12-01T22:30:00Z", bucharest) == date(2026, 12, 2)
    assert local_day("2026-12-01T22:30:00+00:00", UTC) == date(2026, 12, 1)
    assert local_day("2026-12-01T10:00:00") == date(2026, 12, 1)
