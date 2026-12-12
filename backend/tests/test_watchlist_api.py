import sqlite3
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import watchlist as watchlist_api
from app.models.schemas import CreatorCreate, Organization, WatchCandidate, WatchDiscovery
from app.services.indexing import IndexDeps
from app.services.orgs import add_creator
from tests.test_creators_api import YouTubeFake, yt  # noqa: F401  # pyright: ignore[reportUnusedImport]
from tests.test_ledger import seed_sponsors
from tests.test_watchlist import DISCOVERY


@pytest.fixture
def setup(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[int, list[int]]]:
    """The org's catalog and roster, the discovery fixture in DATA_DIR, a fixed day, and the
    background indexing runs recorded instead of run."""
    seed_sponsors(conn, org.id)
    add_creator(conn, org.id, CreatorCreate(name="Selly", tiktok_handle="@selly"))
    target = tmp_path / "imports" / "chrome" / "discovery"
    target.mkdir(parents=True)
    (target / "emag.json").write_bytes((DISCOVERY / "emag.json").read_bytes())
    monkeypatch.setattr(watchlist_api, "today", lambda: date(2026, 12, 12))
    calls: list[tuple[int, list[int]]] = []

    def record(org_id: int, ids: Sequence[int], deps: IndexDeps) -> None:
        calls.append((org_id, list(ids)))

    monkeypatch.setattr(watchlist_api, "index_creators", record)
    return calls


def test_discover_returns_candidates_and_queues_the_promoted(
    client: TestClient,
    org_headers: dict[str, str],
    org: Organization,
    yt: YouTubeFake,  # noqa: F811
    setup: list[tuple[int, list[int]]],
) -> None:
    response = client.post("/api/watchlist/discover", headers=org_headers)
    assert response.status_code == 200
    result = WatchDiscovery.model_validate(response.json())
    assert result.new_candidates == 3  # Outside One, newface, ghost: trending adds none
    assert result.candidates[0].name == "Outside One"
    watching = [c for c in result.candidates if c.status == "watching"]
    assert len(watching) == 3 and len(result.promoted_ids) == 3
    queued = [i for _, ids in setup for i in ids]
    assert setup and all(o == org.id for o, _ in setup)
    assert len(queued) == 3  # Instagram creators are indexed too (#106)
    trending = [r for r in yt.requests if r.url.path.endswith("/videos")]
    assert trending[0].url.params["chart"] == "mostPopular"
    assert trending[0].url.params["regionCode"] == "RO"


def test_list_is_strongest_first_and_filters_by_status(
    client: TestClient,
    org_headers: dict[str, str],
    yt: YouTubeFake,  # noqa: F811
    setup: list[tuple[int, list[int]]],
) -> None:
    client.post("/api/watchlist/discover", headers=org_headers)
    listed = [
        WatchCandidate.model_validate(c)
        for c in client.get("/api/watchlist/candidates", headers=org_headers).json()
    ]
    assert [c.name for c in listed[:2]] == ["Outside One", "newface"]
    watching = client.get(
        "/api/watchlist/candidates", params={"status": "candidate"}, headers=org_headers
    ).json()
    assert watching == []


def test_watch_and_dismiss_paths(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    setup: list[tuple[int, list[int]]],
) -> None:
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Bare', 'tiktok', '@bare', '2026-12-12', '2026-12-12')",
        (org.id,),
    )
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Selly', 'tiktok', '@selly2', '2026-12-12', '2026-12-12')",
        (org.id,),
    )
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Fresh', 'tiktok', '@fresh', '2026-12-12', '2026-12-12')",
        (org.id,),
    )
    for candidate_id in (2, 3):
        conn.execute(
            "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url,"
            " seen_on) VALUES (?, 'paid_post', 'eMAG', 'Paid post for eMAG on 2026-12-10',"
            " 'https://www.tiktok.com/@x/video/1', '2026-12-10')",
            (candidate_id,),
        )
    conn.commit()
    url = "/api/watchlist/candidates/{}/{}"
    missing = client.post(url.format(1, "watch"), headers=org_headers)
    assert missing.status_code == 422
    assert missing.json()["detail"] == "This candidate has no paid post with evidence"
    clash = client.post(url.format(2, "watch"), headers=org_headers)
    assert (clash.status_code, clash.json()["detail"]) == (409, "Selly is on the roster")
    assert client.post(url.format(99, "watch"), headers=org_headers).status_code == 404
    watched = client.post(url.format(3, "watch"), headers=org_headers)
    assert watched.status_code == 200
    candidate = WatchCandidate.model_validate(watched.json())
    assert candidate.status == "watching" and candidate.creator_id is not None
    assert setup == [(org.id, [candidate.creator_id])]
    dismissed = client.post(url.format(1, "dismiss"), headers=org_headers)
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
    assert client.post(url.format(99, "dismiss"), headers=org_headers).status_code == 404


def test_hand_promotion_fails_a_handleless_creator(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    setup: list[tuple[int, list[int]]],
) -> None:  # S2
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, first_seen, last_seen)"
        " VALUES (?, 'Nohandle', 'tiktok', '2026-12-12', '2026-12-12')",
        (org.id,),
    )
    conn.execute(
        "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url, seen_on)"
        " VALUES (1, 'paid_post', 'eMAG', 'Paid post', 'https://x/1', '2026-12-10')"
    )
    conn.commit()
    response = client.post("/api/watchlist/candidates/1/watch", headers=org_headers)
    creator_id = WatchCandidate.model_validate(response.json()).creator_id
    status = conn.execute(
        "SELECT index_status FROM creators WHERE id = ?", (creator_id,)
    ).fetchone()[0]
    assert status == "failed" and setup == []
