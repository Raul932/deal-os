import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, timedelta, timezone

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.api.deps import index_deps
from app.main import app
from app.models.schemas import Audience, CreatorCreate, EntityCreate, Organization
from app.services import indexing, ingest, ledger
from app.services.audience import store_estimate
from app.services.content import IngestedPost, upsert_content_items
from app.services.creators import (
    CreatorTerms,
    creator_terms,
    local_day,
    price_tier,
    top_age_band,
)
from app.services.indexing import IndexDeps, claim, release
from app.services.ledger import detect_creator
from app.services.orgs import add_creator, add_entity, create_org
from app.services.verified_audience import save_verified_audience
from app.services.youtube import YouTubeClient
from tests.test_contract import fixture_as_json
from tests.test_indexing import no_cover
from tests.test_ledger import seed_sponsors, tiktok_post, transport
from tests.test_youtube import CHANNEL, Recorder

PAID_DAY = date(2026, 12, 1)

ESTIMATE = Audience(
    source="estimated",
    age_band_shares={"13-17": 0.3, "18-24": 0.7},
    country_shares={"RO": 1.0},
    language_mix={"ro": 1.0},
    sentiment=0.2,
    confidence=0.6,
)
VERIFIED = Audience(
    source="verified",
    verified_via="oauth",
    age_band_shares={"18-24": 0.6, "25-34": 0.4},
    country_shares={"RO": 0.9, "MD": 0.1},
    language_mix={},
)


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


def test_story_exposure_carries_capture_time(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:  # #164
    r = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a))
    [exposure] = r.json()["exposures"]
    assert (exposure["is_story"], exposure["captured_at"]) == (False, None)
    conn.execute(
        "UPDATE content_items SET is_story = 1, captured_at = ? WHERE id = ?",
        ("2026-12-13T00:00:08.307Z", world.paid_item),
    )
    conn.commit()
    r = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a))
    [exposure] = r.json()["exposures"]
    assert exposure["is_story"] is True
    assert exposure["captured_at"] == "2026-12-13T00:00:08.307000Z"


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


# --- Adding a creator (#52) --------------------------------------------------------------


class YouTubeFake:
    """Serves the YouTube fixtures and records each request. Handles in `unknown` resolve to
    no channel; with `fail` set every request answers 500."""

    def __init__(self, unknown: tuple[str, ...] = ()) -> None:
        self.unknown = unknown
        self.fail = False
        self.requests: list[httpx2.Request] = []
        self._fixtures = Recorder()

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.fail:
            return httpx2.Response(500)
        if request.url.params.get("forHandle") in self.unknown:
            return httpx2.Response(200, json={"items": []})
        return self._fixtures(request)

    def deps(self, tiktok_token: str | None = "TOKEN") -> IndexDeps:
        http = httpx2.Client(transport=httpx2.MockTransport(self))
        return IndexDeps(YouTubeClient("KEY", http), tiktok_token)


@pytest.fixture
def yt(monkeypatch: pytest.MonkeyPatch) -> Iterator[YouTubeFake]:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    fake = YouTubeFake(unknown=("nobody",))
    app.dependency_overrides[index_deps] = fake.deps
    yield fake
    app.dependency_overrides.pop(index_deps, None)


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, list[int]]]:
    """Records the background indexing runs instead of running them."""
    calls: list[tuple[int, list[int]]] = []

    def record(org_id: int, ids: Sequence[int], deps: IndexDeps) -> None:
        calls.append((org_id, list(ids)))

    monkeypatch.setattr(creators_api, "index_creators", record)
    return calls


def test_create_resolves_handle_and_returns_pending(  # AC 1
    client: TestClient,
    org: Organization,
    yt: YouTubeFake,
    queued: list[tuple[int, list[int]]],
) -> None:
    body = {
        "name": " Ana ",
        "youtube_handle": "https://www.youtube.com/@ana",
        "tiktok_handle": "ana",
    }
    r = client.post("/api/creators", json=body, headers=_h(org))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["name"] == "Ana"
    assert created["index_status"] == "pending"
    assert created["handles"]["youtube_channel_id"] == CHANNEL
    assert created["handles"]["youtube_handle"] == "@ana"
    assert created["handles"]["tiktok_handle"] == "@ana"
    [request] = yt.requests
    assert request.url.path.endswith("/channels")
    assert request.url.params["forHandle"] == "ana"
    assert queued == [(org.id, [created["id"]])]


def test_unknown_handle_is_422_and_saves_nothing(  # AC 4
    client: TestClient, org: Organization, yt: YouTubeFake, queued: list[tuple[int, list[int]]]
) -> None:
    r = client.post(
        "/api/creators", json={"name": "Ghost", "youtube_handle": "@nobody"}, headers=_h(org)
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "No YouTube channel has the handle @nobody"
    assert client.get("/api/creators", headers=_h(org)).json() == []
    assert queued == []


@pytest.mark.usefixtures("yt", "queued")
def test_no_handle_is_422(client: TestClient, org: Organization) -> None:
    r = client.post("/api/creators", json={"name": "Ana", "youtube_handle": " "}, headers=_h(org))
    assert r.status_code == 422
    assert r.json()["detail"] == "Give a YouTube or TikTok handle"


@pytest.mark.usefixtures("yt", "queued")
def test_blank_name_is_422(client: TestClient, org: Organization) -> None:
    r = client.post("/api/creators", json={"name": "  ", "tiktok_handle": "a"}, headers=_h(org))
    assert r.status_code == 422
    assert r.json()["detail"] == "Type a name"


@pytest.mark.usefixtures("yt", "queued")
def test_duplicate_name_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    add_creator(conn, org.id, CreatorCreate(name="Ana"))
    r = client.post("/api/creators", json={"name": "ana", "tiktok_handle": "a"}, headers=_h(org))
    assert r.status_code == 409
    assert r.json()["detail"] == "Ana already exists"


@pytest.mark.usefixtures("yt", "queued")
def test_entity_from_other_org_is_422(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other")
    entity, _ = add_entity(conn, other.id, EntityCreate(name="Theirs", kind="agency"))
    body = {"name": "Ana", "tiktok_handle": "a", "entity_id": entity.id}
    r = client.post("/api/creators", json=body, headers=_h(org))
    assert r.status_code == 422
    assert r.json()["detail"] == f"Unknown own brand: {entity.id}"


@pytest.mark.usefixtures("queued")
def test_missing_youtube_key_is_503(client: TestClient, org: Organization) -> None:
    app.dependency_overrides[index_deps] = lambda: IndexDeps(None, None)
    try:
        r = client.post(
            "/api/creators", json={"name": "Ana", "youtube_handle": "@ana"}, headers=_h(org)
        )
    finally:
        app.dependency_overrides.pop(index_deps, None)
    assert r.status_code == 503
    assert r.json()["detail"] == "YOUTUBE_API_KEY is not set"


@pytest.mark.usefixtures("queued")
def test_youtube_error_is_502(client: TestClient, org: Organization, yt: YouTubeFake) -> None:
    yt.fail = True
    r = client.post(
        "/api/creators", json={"name": "Ana", "youtube_handle": "@ana"}, headers=_h(org)
    )
    assert r.status_code == 502
    assert r.json()["detail"] == "channels returned 500"


@pytest.mark.usefixtures("queued")
def test_tiktok_only_makes_no_youtube_call(
    client: TestClient, org: Organization, yt: YouTubeFake
) -> None:
    r = client.post(
        "/api/creators",
        json={"name": "Tik", "tiktok_handle": "https://www.tiktok.com/@tik", "is_roster": False},
        headers=_h(org),
    )
    assert r.status_code == 201
    assert r.json()["handles"]["tiktok_handle"] == "@tik"
    assert r.json()["is_roster"] is False
    assert yt.requests == []


@pytest.mark.usefixtures("queued")
def test_given_channel_id_skips_resolving(
    client: TestClient, org: Organization, yt: YouTubeFake
) -> None:
    body = {"name": "Ana", "youtube_handle": "@ana", "youtube_channel_id": "UCgiven"}
    r = client.post("/api/creators", json=body, headers=_h(org))
    assert r.status_code == 201
    assert r.json()["handles"]["youtube_channel_id"] == "UCgiven"
    assert yt.requests == []


def test_post_then_get_shows_ready(  # AC 2
    client: TestClient, org: Organization, yt: YouTubeFake, monkeypatch: pytest.MonkeyPatch
) -> None:
    def one_post(*args: object, **kwargs: object) -> list[IngestedPost]:
        return [tiktok_post()]

    monkeypatch.setattr(ledger, "evidence_image", no_cover)
    monkeypatch.setattr(ingest, "latest_posts", one_post)
    body = {"name": "Ana", "youtube_handle": "@ana", "tiktok_handle": "@ana"}
    r = client.post("/api/creators", json=body, headers=_h(org))
    assert r.status_code == 201
    assert r.json()["index_status"] == "pending"
    [listed] = client.get("/api/creators", headers=_h(org)).json()
    assert (listed["index_status"], listed["index_error"]) == ("ready", None)
    assert listed["median_views_10"] is not None


# --- Reindex and the creators CSV import (#52) -------------------------------------------


@pytest.fixture
def offline_tiktok(monkeypatch: pytest.MonkeyPatch) -> None:
    def one_post(*args: object, **kwargs: object) -> list[IngestedPost]:
        return [tiktok_post()]

    monkeypatch.setattr(ledger, "evidence_image", no_cover)
    monkeypatch.setattr(ingest, "latest_posts", one_post)


@pytest.mark.usefixtures("offline_tiktok")
def test_reindex_brings_failed_to_ready(  # AC 2
    client: TestClient, org: Organization, yt: YouTubeFake
) -> None:
    yt.fail = True  # the first run fails; a failed fetch is never cached
    body = {"name": "Ana", "youtube_channel_id": CHANNEL}
    created = client.post("/api/creators", json=body, headers=_h(org)).json()
    [listed] = client.get("/api/creators", headers=_h(org)).json()
    assert (listed["index_status"], listed["index_error"]) == ("failed", "channels returned 500")
    yt.fail = False
    r = client.post(f"/api/creators/{created['id']}/reindex", headers=_h(org))
    assert r.status_code == 200
    assert (r.json()["index_status"], r.json()["index_error"]) == ("pending", None)
    [listed] = client.get("/api/creators", headers=_h(org)).json()
    assert (listed["index_status"], listed["index_error"]) == ("ready", None)


def test_reindex_other_org_is_404(client: TestClient, world: World) -> None:
    r = client.post(f"/api/creators/{world.selly}/reindex", headers=_h(world.org_b))
    assert r.status_code == 404
    assert r.json()["detail"] == "Creator not found"


def test_reindex_while_running_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    ana, _ = add_creator(conn, org.id, CreatorCreate(name="Ana", tiktok_handle="@ana"))
    assert claim(ana.id)
    try:
        r = client.post(f"/api/creators/{ana.id}/reindex", headers=_h(org))
    finally:
        release(ana.id)
    assert r.status_code == 409
    assert r.json()["detail"] == "Ana is already indexing"


IMPORT_CSV = (
    "﻿name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,"
    "instagram_handle,notes\n"
    "New One,,true,,https://www.youtube.com/@ana,ana,,\n"
    ",,true,,,,,\n"
    "New Two,,false,,,@two,,\n"
    "No Handle,,true,,,,,\n"
)


@pytest.mark.usefixtures("offline_tiktok", "yt")
def test_import_creators_counts_and_indexes_touched_rows(  # AC 5
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old, _ = add_creator(conn, org.id, CreatorCreate(name="Old One", tiktok_handle="@old"))
    claimed: list[int] = []
    real_claim = indexing.claim

    def spy(creator_id: int) -> bool:
        claimed.append(creator_id)
        return real_claim(creator_id)

    monkeypatch.setattr(indexing, "claim", spy)
    files = {"file": ("creators.csv", IMPORT_CSV.encode("utf-8"), "text/csv")}
    r = client.post("/api/creators/import", files=files, headers=_h(org))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "created": 3,
        "updated": 0,
        "skipped": 1,
        "errors": ["row 2: missing name"],
    }
    status = {
        c["name"]: (
            c["index_status"],
            c["handles"]["youtube_handle"],
            c["handles"]["tiktok_handle"],
        )
        for c in client.get("/api/creators", headers=_h(org)).json()
    }
    assert status == {
        "New One": ("ready", "@ana", "@ana"),
        "New Two": ("ready", None, "@two"),
        "No Handle": ("failed", None, None),
        "Old One": ("pending", None, "@old"),
    }
    assert old.id not in claimed and len(claimed) == 2


@pytest.mark.usefixtures("queued")
def test_import_skips_ready_rows(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    queued: list[tuple[int, list[int]]],
) -> None:
    ready, _ = add_creator(conn, org.id, CreatorCreate(name="Done", tiktok_handle="@done"))
    conn.execute("UPDATE creators SET index_status = 'ready' WHERE id = ?", (ready.id,))
    conn.commit()
    files = {"file": ("c.csv", b"name,tiktok_handle\nDone,@done\n", "text/csv")}
    r = client.post("/api/creators/import", files=files, headers=_h(org))
    assert r.json()["updated"] == 1
    assert queued == []


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        (b"name\n\xff\xfe\x00bad\n", "The file is not UTF-8 CSV"),
        (b"handle\n@ana\n", "missing column: name"),
    ],
)
def test_import_bad_file_is_422(
    client: TestClient, org: Organization, content: bytes, detail: str
) -> None:
    files = {"file": ("c.csv", content, "text/csv")}
    r = client.post("/api/creators/import", files=files, headers=_h(org))
    assert r.status_code == 422
    assert r.json()["detail"] == detail


def test_profile_shows_estimated_audience(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:
    store_estimate(conn, world.selly, ESTIMATE)
    profile = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()
    assert profile["estimated_audience"]["age_band_shares"] == {"13-17": 0.3, "18-24": 0.7}
    assert profile["estimated_audience"]["source"] == "estimated"
    assert profile["verified_audience"] is None
    assert profile["creator"]["audience_source"] == "estimated"


def test_profile_serves_the_verified_audience(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:
    audience = Audience(
        source="verified",
        verified_via="import",
        age_band_shares={"13-17": 0.1, "18-24": 0.5, "25-34": 0.3, "35+": 0.1},
        country_shares={"RO": 1.0},
        language_mix={},
        gender_shares={"female": 0.6, "male": 0.4},
    )
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified' WHERE id = ?",
        (audience.model_dump_json(), world.selly),
    )
    conn.commit()
    profile = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()
    assert profile["verified_audience"]["verified_via"] == "import"
    assert profile["verified_audience"]["age_band_shares"]["13-17"] == 0.1
    assert profile["creator"]["audience_source"] == "verified"


def test_profile_ignores_a_malformed_verified_audience(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:
    conn.execute(
        "UPDATE creators SET verified_audience_json = '{not json' WHERE id = ?", (world.selly,)
    )
    conn.commit()
    r = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a))
    assert r.status_code == 200
    assert r.json()["verified_audience"] is None


def test_paid_count_counts_video_and_brand_once(
    conn: sqlite3.Connection, client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, timestamp_sec, evidence_url, matched_text, confidence, posted_at,"
        " detector) VALUES (?, ?, 'Glovo', 'food_delivery', 'paid_ad', 12, 'u', 'q', 0.9,"
        " '2026-12-01T10:00:00+00:00', 'layer2_audio')",
        (world.selly, world.paid_item),
    )
    conn.commit()
    _today(monkeypatch, PAID_DAY + timedelta(days=10))
    [selly, _] = client.get("/api/creators", headers=_h(world.org_a)).json()
    assert selly["paid_exposures_count"] == 1


# --- Why watched (#92) ---------------------------------------------------------------------

WATCH_DAY = date(2026, 12, 12)


def _reasons(client: TestClient, org: Organization, creator_id: int) -> list[tuple[str, ...]]:
    profile = client.get(f"/api/creators/{creator_id}", headers=_h(org)).json()
    return [
        (r["source"], r["text"], r["evidence_url"], r["seen_on"]) for r in profile["watch_reasons"]
    ]


def test_hand_added_watchlist_creator_gets_a_manual_reason(
    client: TestClient,
    org: Organization,
    yt: YouTubeFake,
    queued: list[tuple[int, list[int]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _today(monkeypatch, WATCH_DAY)
    body = {"name": "Outside", "is_roster": False, "youtube_handle": "@outside"}
    created = client.post("/api/creators", json=body, headers=_h(org)).json()
    assert _reasons(client, org, created["id"]) == [
        (
            "manual",
            "Added by the agency on 2026-12-12",
            "https://www.youtube.com/@outside",
            "2026-12-12",
        )
    ]


def test_roster_creator_gets_no_reason(
    client: TestClient,
    org: Organization,
    yt: YouTubeFake,
    queued: list[tuple[int, list[int]]],
) -> None:
    created = client.post(
        "/api/creators", json={"name": "Inside", "tiktok_handle": "@inside"}, headers=_h(org)
    ).json()
    assert _reasons(client, org, created["id"]) == []


def test_csv_watchlist_row_gets_a_manual_reason(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    queued: list[tuple[int, list[int]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _today(monkeypatch, WATCH_DAY)
    text = "name,is_roster,tiktok_handle,instagram_handle\nWatchy,no,watchy,\nInsta,no,,insta\n"
    files = {"file": ("creators.csv", text.encode("utf-8"), "text/csv")}
    assert client.post("/api/creators/import", files=files, headers=_h(org)).status_code == 200
    ids = {
        r["name"]: r["id"]
        for r in conn.execute("SELECT id, name FROM creators WHERE org_id = ?", (org.id,))
    }
    assert _reasons(client, org, ids["Watchy"]) == [
        (
            "manual",
            "Added by the agency on 2026-12-12",
            "https://www.tiktok.com/@watchy",
            "2026-12-12",
        )
    ]
    assert _reasons(client, org, ids["Insta"])[0][2] == "https://www.instagram.com/insta/"


def test_promoted_creator_profile_lists_its_reasons(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    from app.services import watchlist
    from tests.test_watchlist import paid

    seed_sponsors(conn, org.id)
    cid, _ = watchlist.record_found(conn, org.id, paid("fresh", "eMAG", WATCH_DAY), WATCH_DAY)
    watchlist.record_found(conn, org.id, paid("fresh", "Glovo", date(2026, 12, 3)), WATCH_DAY)
    assert cid is not None
    result = watchlist.watch_candidate(conn, org.id, cid)
    assert result is not None and result[1] is not None
    assert [(r[0], r[1]) for r in _reasons(client, org, result[1])] == [
        ("paid_post", "Paid post for eMAG on 2026-12-12"),
        ("paid_post", "Paid post for Glovo on 2026-12-03"),
    ]


def test_manual_add_merges_into_a_discovered_candidate(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    yt: YouTubeFake,
    queued: list[tuple[int, list[int]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import watchlist
    from tests.test_watchlist import paid

    _today(monkeypatch, WATCH_DAY)
    cid, _ = watchlist.record_found(
        conn, org.id, paid("found", "eMAG", date(2026, 12, 3)), WATCH_DAY
    )
    body = {"name": "Found Person", "is_roster": False, "tiktok_handle": "@found"}
    created = client.post("/api/creators", json=body, headers=_h(org)).json()
    candidates = watchlist.list_candidates(conn, org.id)
    assert [(c.id, c.status, c.creator_id) for c in candidates] == [
        (cid, "watching", created["id"])
    ]
    assert {r[0] for r in _reasons(client, org, created["id"])} == {"manual", "paid_post"}


def _summary(client: TestClient, world: World, creator_id: int) -> dict[str, object]:
    rows = client.get("/api/creators", headers=_h(world.org_a)).json()
    return next(r for r in rows if r["id"] == creator_id)


def test_summary_audience_is_the_estimate(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:
    store_estimate(conn, world.selly, ESTIMATE)
    audience = _summary(client, world, world.selly)["audience"]
    assert isinstance(audience, dict)
    assert audience["source"] == "estimated"
    assert audience["confidence"] == 0.6


def test_summary_audience_prefers_verified(
    client: TestClient, world: World, conn: sqlite3.Connection
) -> None:
    store_estimate(conn, world.selly, ESTIMATE)
    save_verified_audience(conn, world.selly, VERIFIED)
    conn.commit()
    audience = _summary(client, world, world.selly)["audience"]
    assert isinstance(audience, dict)
    assert audience["source"] == "verified"
    assert audience["verified_via"] == "oauth"


def test_summary_audience_is_none_without_data(client: TestClient, world: World) -> None:
    assert _summary(client, world, world.watcher)["audience"] is None


def test_patch_sets_premium_fields(client: TestClient, world: World) -> None:
    body = {"is_premium": True, "base_fee_eur": 15000, "refused_categories": ["betting"]}
    r = client.patch(f"/api/creators/{world.selly}", json=body, headers=_h(world.org_a))
    assert r.status_code == 200
    got = r.json()
    assert (got["is_premium"], got["base_fee_eur"], got["refused_categories"]) == (
        True,
        15000.0,
        ["betting"],
    )
    listed = {c["id"]: c for c in client.get("/api/creators", headers=_h(world.org_a)).json()}
    selly = listed[world.selly]
    assert (selly["is_premium"], selly["base_fee_eur"], selly["refused_categories"]) == (
        True,
        15000.0,
        ["betting"],
    )


def test_patch_premium_without_fee_is_422(client: TestClient, world: World) -> None:
    r = client.patch(
        f"/api/creators/{world.selly}", json={"is_premium": True}, headers=_h(world.org_a)
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "A premium creator needs a base fee above 0"


def test_patch_zero_fee_is_422(client: TestClient, world: World) -> None:
    body = {"is_premium": True, "base_fee_eur": 0}
    r = client.patch(f"/api/creators/{world.selly}", json=body, headers=_h(world.org_a))
    assert r.status_code == 422


def test_patch_unknown_refused_category_is_422(client: TestClient, world: World) -> None:
    body = {"refused_categories": ["casino"]}
    r = client.patch(f"/api/creators/{world.selly}", json=body, headers=_h(world.org_a))
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: casino"


def test_patch_null_fields_keep_stored_values(client: TestClient, world: World) -> None:
    url = f"/api/creators/{world.selly}"
    body = {
        "is_premium": True,
        "base_fee_eur": 15000,
        "refused_categories": ["betting", "beer", "betting"],
    }
    assert client.patch(url, json=body, headers=_h(world.org_a)).json()["refused_categories"] == [
        "betting",
        "beer",
    ]
    r = client.patch(url, json={"is_premium": False}, headers=_h(world.org_a))
    assert r.status_code == 200
    got = r.json()
    assert (got["is_premium"], got["base_fee_eur"], got["refused_categories"]) == (
        False,
        15000.0,
        ["betting", "beer"],
    )
    # null keeps the stored value on every field but `entity_id` and `default_cpm_eur`
    nulls = {
        "name": None,
        "is_roster": None,
        "is_premium": None,
        "base_fee_eur": None,
        "refused_categories": None,
        "category_factors": None,
    }
    r = client.patch(url, json=nulls, headers=_h(world.org_a))
    assert r.status_code == 200
    got = r.json()
    assert (got["name"], got["is_roster"], got["base_fee_eur"]) == ("Selly", True, 15000.0)
    assert got["refused_categories"] == ["betting", "beer"]


def test_patch_other_orgs_creator_is_404(client: TestClient, world: World) -> None:
    body = {"is_premium": False}
    r = client.patch(f"/api/creators/{world.other}", json=body, headers=_h(world.org_a))
    assert r.status_code == 404
    assert r.json()["detail"] == "Creator not found"


def test_premium_flag_without_fee_has_no_terms(  # Review Focus 1
    conn: sqlite3.Connection, world: World
) -> None:
    conn.execute(
        "UPDATE creators SET is_premium = 1, base_fee_eur = NULL WHERE id = ?", (world.selly,)
    )
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (world.selly,)).fetchone()
    assert creator_terms(row).base_fee_eur is None
    conn.execute("UPDATE creators SET base_fee_eur = 15000 WHERE id = ?", (world.selly,))
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (world.selly,)).fetchone()
    assert creator_terms(row) == CreatorTerms(15000.0, (), {})


@pytest.mark.parametrize("fee", ["Infinity", "-Infinity", "NaN", "-5", "0", "1e12"])
def test_patch_non_finite_or_absurd_fee_is_422(client: TestClient, world: World, fee: str) -> None:
    r = client.patch(
        f"/api/creators/{world.selly}",
        content=f'{{"is_premium": true, "base_fee_eur": {fee}}}',
        headers={**_h(world.org_a), "Content-Type": "application/json"},
    )
    assert r.status_code == 422


def _patch(client: TestClient, world: World, body: object, creator: int | None = None):
    return client.patch(
        f"/api/creators/{creator or world.selly}", json=body, headers=_h(world.org_a)
    )


def test_patch_sets_own_multipliers(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"category_factors": {"betting": 5}})
    assert r.status_code == 200 and r.json()["category_factors"] == {"betting": 5.0}
    assert _summary(client, world, world.selly)["category_factors"] == {"betting": 5.0}


@pytest.mark.parametrize(
    "factors", [{"casino": 2}, {"betting": 0}, {"betting": 11}, {"betting": "NaN"}]
)
def test_patch_bad_multiplier_is_422(
    client: TestClient, world: World, factors: dict[str, object]
) -> None:
    r = _patch(client, world, {"category_factors": factors})
    assert r.status_code == 422
    assert _summary(client, world, world.selly)["category_factors"] == {}


def test_patch_refused_and_multiplied_is_422(client: TestClient, world: World) -> None:
    body = {"refused_categories": ["betting"], "category_factors": {"betting": 5}}
    r = _patch(client, world, body)
    assert r.status_code == 422
    assert r.json()["detail"] == "betting cannot be both refused and have its own multiplier"
    got = _summary(client, world, world.selly)
    assert (got["refused_categories"], got["category_factors"]) == ([], {})


def test_patch_refusal_against_stored_multiplier_is_422(client: TestClient, world: World) -> None:
    assert _patch(client, world, {"category_factors": {"betting": 5}}).status_code == 200
    r = _patch(client, world, {"refused_categories": ["betting"]})
    assert r.status_code == 422
    assert r.json()["detail"] == "betting cannot be both refused and have its own multiplier"
    assert _summary(client, world, world.selly)["refused_categories"] == []


def test_patch_refusal_works_without_premium(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"is_premium": False, "refused_categories": ["betting"]})
    assert r.status_code == 200
    assert (r.json()["is_premium"], r.json()["refused_categories"]) == (False, ["betting"])


def test_patch_details(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"name": "  Selly 2 ", "is_roster": False})
    assert r.status_code == 200
    assert (r.json()["name"], r.json()["is_roster"]) == ("Selly 2", False)
    got = _summary(client, world, world.selly)
    assert (got["name"], got["is_roster"]) == ("Selly 2", False)


def test_patch_taken_name_is_409(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"name": "watcher"})
    assert r.status_code == 409
    assert r.json()["detail"] == "watcher already exists"
    assert _summary(client, world, world.selly)["name"] == "Selly"


def test_patch_same_name_other_case_on_itself_is_200(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"name": "SELLY"})
    assert r.status_code == 200 and r.json()["name"] == "SELLY"


def test_patch_unchanged_name_with_a_case_twin_is_200(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    conn.execute("UPDATE creators SET name = 'Ana' WHERE id = ?", (world.selly,))
    conn.execute("UPDATE creators SET name = 'ana' WHERE id = ?", (world.watcher,))
    conn.commit()
    r = _patch(client, world, {"name": "Ana", "is_roster": False})
    assert r.status_code == 200 and r.json()["name"] == "Ana"
    # A real rename onto a case twin is still a 409.
    r = _patch(client, world, {"name": "ANA"})
    assert r.status_code == 409


def test_multiplier_below_one_hundredth_is_422(client: TestClient, world: World) -> None:
    for bad in (0.0001, 0.009, 0, -1):
        assert _patch(client, world, {"category_factors": {"betting": bad}}).status_code == 422
        r = _preview(client, world, {"is_premium": False, "category_factors": {"betting": bad}})
        assert r.status_code == 422
    assert _patch(client, world, {"category_factors": {"betting": 0.01}}).status_code == 200


def test_patch_unknown_field_is_422(client: TestClient, world: World) -> None:
    r = _patch(client, world, {"category_factor": {"betting": 5}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["type"] == "extra_forbidden"


def test_preview_unknown_field_is_422(client: TestClient, world: World) -> None:
    r = _preview(client, world, {"is_premium": False, "refused_category": ["betting"]})
    assert r.status_code == 422
    assert r.json()["detail"][0]["type"] == "extra_forbidden"


def test_patch_clears_cpm_and_agency_with_null(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    agency, _ = add_entity(conn, world.org_a.id, EntityCreate(name="Agency A", kind="agency"))
    r = _patch(client, world, {"default_cpm_eur": 12.5, "entity_id": agency.id})
    assert r.status_code == 200
    assert (r.json()["default_cpm_eur"], r.json()["entity_id"]) == (12.5, agency.id)
    r = _patch(client, world, {"default_cpm_eur": None, "entity_id": None})
    assert r.status_code == 200
    assert (r.json()["default_cpm_eur"], r.json()["entity_id"]) == (None, None)


def test_patch_unknown_agency_is_422(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    theirs, _ = add_entity(conn, world.org_b.id, EntityCreate(name="Agency B", kind="agency"))
    r = _patch(client, world, {"entity_id": theirs.id})
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown own brand"
    assert _summary(client, world, world.selly)["entity_id"] is None


# --- The pricing editor's view and preview (#117) ----------------------------------------


def _set_views(conn: sqlite3.Connection, creator_id: int, views: int | None) -> None:
    conn.execute("UPDATE creators SET median_views_10 = ? WHERE id = ?", (views, creator_id))
    conn.commit()


def _preview(client: TestClient, world: World, body: object, creator: int | None = None):
    return client.post(
        f"/api/creators/{creator or world.selly}/pricing/preview",
        json=body,
        headers=_h(world.org_a),
    )


def test_profile_pricing_lists_rules_and_defaults(client: TestClient, world: World) -> None:
    body = {
        "is_premium": True,
        "base_fee_eur": 25000,
        "category_factors": {"betting": 5},
        "refused_categories": ["spirits"],
    }
    assert _patch(client, world, body).status_code == 200
    p = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()["pricing"]
    rows = {r["category"]: r for r in p["listed"]}
    assert [r["category"] for r in p["listed"]] == ["energy_drinks", "beer", "betting", "spirits"]
    assert (rows["betting"]["own_factor"], rows["betting"]["price_eur"]) == (5.0, 125000.0)
    assert rows["betting"]["default_factor"] == 1.8
    assert (rows["beer"]["default_factor"], rows["beer"]["price_eur"]) == (1.4, 35000.0)
    assert rows["beer"]["own_factor"] is None
    assert rows["energy_drinks"]["price_eur"] == 28750.0
    assert (rows["spirits"]["refused"], rows["spirits"]["price_eur"]) == (True, None)
    assert (p["mode"], p["base_eur"], p["other_factor"], p["partner_factor"]) == (
        "premium",
        25000.0,
        1.0,
        0.9,
    )
    assert p["cpm_eur"] is None
    assert len(p["categories"]) == 25


def test_profile_pricing_of_a_cpm_creator(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    _set_views(conn, world.selly, 200000)
    p = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()["pricing"]
    rows = {r["category"]: r for r in p["listed"]}
    assert (p["mode"], p["base_eur"], p["cpm_eur"], p["tier_cpm_eur"]) == (
        "cpm",
        2000.0,
        10.0,
        10.0,
    )
    assert rows["betting"]["price_eur"] == 3600.0


def test_preview_prices_a_draft_and_saves_nothing(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    _set_views(conn, world.selly, 200000)
    before = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()
    draft = {"is_premium": False, "category_factors": {"betting": 2}, "extra_categories": ["cars"]}
    r = _preview(client, world, draft)
    assert r.status_code == 200, r.text
    p = r.json()
    rows = {row["category"]: row for row in p["listed"]}
    assert (p["mode"], p["cpm_eur"]) == ("cpm", 10.0)
    assert (rows["betting"]["own_factor"], rows["betting"]["price_eur"]) == (2.0, 4000.0)
    assert (rows["cars"]["default_factor"], rows["cars"]["price_eur"]) == (1.0, 2000.0)
    assert [row["category"] for row in p["listed"]] == ["energy_drinks", "beer", "betting", "cars"]
    after = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()
    assert after == before


def test_preview_uses_the_drafts_own_cpm(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:
    _set_views(conn, world.selly, 200000)
    p = _preview(client, world, {"is_premium": False, "default_cpm_eur": 12.5}).json()
    assert (p["cpm_eur"], p["tier_cpm_eur"], p["base_eur"]) == (12.5, 10.0, 2500.0)


def test_preview_base_fee_draft(client: TestClient, world: World) -> None:
    p = _preview(
        client, world, {"is_premium": True, "base_fee_eur": 25000, "category_factors": {"beer": 3}}
    ).json()
    rows = {row["category"]: row for row in p["listed"]}
    assert (p["mode"], p["base_eur"], p["cpm_eur"]) == ("premium", 25000.0, None)
    assert rows["beer"]["price_eur"] == 75000.0


def test_preview_without_views_has_no_prices(
    conn: sqlite3.Connection, client: TestClient, world: World
) -> None:  # Review Focus 1
    _set_views(conn, world.selly, None)
    r = _preview(client, world, {"is_premium": False, "category_factors": {"betting": 2}})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["base_eur"], p["cpm_eur"], p["tier_cpm_eur"]) == (None, None, None)
    assert p["listed"] and all(row["price_eur"] is None for row in p["listed"])
    profile = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a))
    assert profile.status_code == 200
    assert profile.json()["pricing"]["base_eur"] is None


@pytest.mark.parametrize(
    ("draft", "detail"),
    [
        ({"is_premium": False, "refused_categories": ["casino"]}, "Unknown category: casino"),
        ({"is_premium": False, "category_factors": {"casino": 2}}, "Unknown category: casino"),
        ({"is_premium": False, "extra_categories": ["casino"]}, "Unknown category: casino"),
        (
            {
                "is_premium": False,
                "refused_categories": ["betting"],
                "category_factors": {"betting": 5},
            },
            "betting cannot be both refused and have its own multiplier",
        ),
        ({"is_premium": True}, "A premium creator needs a base fee above 0"),
    ],
)
def test_preview_bad_draft_is_422(
    client: TestClient, world: World, draft: dict[str, object], detail: str
) -> None:
    r = _preview(client, world, draft)
    assert r.status_code == 422
    assert r.json()["detail"] == detail


@pytest.mark.parametrize("factors", [{"betting": 0}, {"betting": 11}])
def test_preview_multiplier_out_of_range_is_422(
    client: TestClient, world: World, factors: dict[str, float]
) -> None:
    r = _preview(client, world, {"is_premium": False, "category_factors": factors})
    assert r.status_code == 422


def test_preview_other_orgs_creator_is_404(client: TestClient, world: World) -> None:
    r = _preview(client, world, {"is_premium": False}, creator=world.other)
    assert r.status_code == 404


def _store_stale_rules(conn: sqlite3.Connection, creator_id: int) -> None:
    conn.execute(
        "UPDATE creators SET refused_categories_json = ?, category_factors_json = ? WHERE id = ?",
        ('["casino"]', '{"casino_2": 2.0}', creator_id),
    )
    conn.commit()


def test_patch_without_rules_ignores_a_stale_stored_category(  # review S1
    client: TestClient, conn: sqlite3.Connection, world: World
) -> None:
    _store_stale_rules(conn, world.selly)
    r = client.patch(
        f"/api/creators/{world.selly}", json={"name": "Selly Renamed"}, headers=_h(world.org_a)
    )
    assert r.status_code == 200
    assert r.json()["name"] == "Selly Renamed"


def test_patch_that_resends_a_stale_category_is_not_rejected_but_a_new_one_is(  # review S1
    client: TestClient, conn: sqlite3.Connection, world: World
) -> None:
    _store_stale_rules(conn, world.selly)
    url = f"/api/creators/{world.selly}"
    ok = client.patch(
        url, json={"refused_categories": ["casino", "betting"]}, headers=_h(world.org_a)
    )
    assert ok.status_code == 200
    bad = client.patch(
        url, json={"refused_categories": ["casino", "poker"]}, headers=_h(world.org_a)
    )
    assert bad.status_code == 422
    assert bad.json()["detail"] == "Unknown category: poker"


# --- What the creators page filters read (#131 Part D) ---------------------------------------


def _listed(client: TestClient, org: Organization, creator_id: int) -> dict[str, object]:
    [row] = [
        c for c in client.get("/api/creators", headers=_h(org)).json() if c["id"] == creator_id
    ]
    return row


def test_summary_lists_the_platforms_with_a_handle(  # D1
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    both, _ = add_creator(
        conn, org.id, CreatorCreate(name="Both", youtube_handle="@both", tiktok_handle="@both")
    )
    insta, _ = add_creator(conn, org.id, CreatorCreate(name="Insta", instagram_handle="@insta"))
    blank, _ = add_creator(conn, org.id, CreatorCreate(name="Blank", tiktok_handle="  "))
    assert _listed(client, org, both.id)["platforms"] == ["youtube", "tiktok"]
    assert _listed(client, org, insta.id)["platforms"] == ["instagram"]
    assert _listed(client, org, blank.id)["platforms"] == []


@pytest.mark.parametrize(
    ("views", "tier"),
    [(49_999, "micro"), (50_000, "mid"), (499_999, "mid"), (500_000, "top"), (None, None)],
)
def test_summary_price_tier_follows_median_views(  # D1
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    views: int | None,
    tier: str | None,
) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Sized", tiktok_handle="@sized"))
    conn.execute("UPDATE creators SET median_views_10 = ? WHERE id = ?", (views, creator.id))
    conn.commit()
    assert _listed(client, org, creator.id)["price_tier"] == tier


def test_summary_top_age_band_is_the_largest_share(  # D1
    client: TestClient, conn: sqlite3.Connection, world: World
) -> None:
    assert _listed(client, world.org_a, world.selly)["top_age_band"] is None  # no audience
    store_estimate(conn, world.selly, ESTIMATE)  # 13-17: 0.3, 18-24: 0.7
    assert _listed(client, world.org_a, world.selly)["top_age_band"] == "18-24"
    tie = Audience(
        source="verified",
        verified_via="import",
        age_band_shares={"35+": 0.4, "25-34": 0.4, "18-24": 0.2},
        country_shares={"RO": 1.0},
        language_mix={},
    )
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified' WHERE id = ?",
        (tie.model_dump_json(), world.selly),
    )
    conn.commit()
    # the shown audience is the verified one; a tie goes to the younger band
    assert _listed(client, world.org_a, world.selly)["top_age_band"] == "25-34"


def test_top_age_band_ignores_unknown_labels_and_empty_shares() -> None:  # D1
    odd = Audience(
        source="estimated",
        age_band_shares={"55+": 0.9, "13-17": 0.1},
        country_shares={},
        language_mix={},
    )
    empty = Audience(source="estimated", age_band_shares={}, country_shares={}, language_mix={})
    assert top_age_band(odd) == "13-17"
    assert top_age_band(empty) is None
    assert top_age_band(None) is None
    assert price_tier(None) is None


def test_list_loads_pricing_once_for_all_creators(  # S1
    client: TestClient, world: World, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    for i in range(4):
        cid, _ = add_creator(conn, world.org_a.id, CreatorCreate(name=f"Extra {i}"))
        conn.execute("UPDATE creators SET median_views_10 = 50000 WHERE id = ?", (cid.id,))
    conn.commit()
    from app.services import creators as creators_service

    calls: list[int] = []
    real = creators_service.load_pricing

    def counting() -> object:
        calls.append(1)
        return real()

    monkeypatch.setattr(creators_service, "load_pricing", counting)
    rows = client.get("/api/creators", headers=_h(world.org_a)).json()
    assert len(rows) >= 6
    assert len(calls) == 1
    assert any(r["price_tier"] is not None for r in rows)
