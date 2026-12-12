import json
import logging
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import data_dir
from app.models.schemas import CreatorCreate, Organization
from app.services.google_oauth import SCOPES, sign_state, verify_state
from app.services.orgs import add_creator
from app.services.token_store import tokens_path

FIXTURES = Path(__file__).parent / "fixtures" / "youtube_analytics"
ACCESS = "ya29.SECRET"
REFRESH = "1//SECRET"
SECRET = "csecret"
PROFILE = "http://localhost:3000/creators/{id}"

UseGoogle = Callable[[Callable[[httpx2.Request], httpx2.Response]], None]


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _channels(channel_id: str, title: str = "Test Channel") -> dict[str, Any]:
    body = _fixture("channels_mine.json")
    body["items"][0]["id"] = channel_id
    body["items"][0]["snippet"]["title"] = title
    return body


class FakeGoogle:
    """The token endpoint, `channels.list?mine=true` and the two Analytics reports."""

    def __init__(self) -> None:
        self.scope = " ".join(SCOPES)
        self.channel = "UC1"
        self.age_rows: list[Any] | None = None
        self.report_status = 200
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            return httpx2.Response(
                200,
                json={
                    "access_token": ACCESS,
                    "refresh_token": REFRESH,
                    "expires_in": 3599,
                    "scope": self.scope,
                    "token_type": "Bearer",
                },
            )
        if url.startswith("https://www.googleapis.com/youtube/v3/channels"):
            return httpx2.Response(200, json=_channels(self.channel))
        if url.startswith("https://youtubeanalytics.googleapis.com/v2/reports"):
            if self.report_status != 200:
                return httpx2.Response(self.report_status, json={"error": "boom"})
            if request.url.params.get("dimensions") == "country":
                return httpx2.Response(200, json=_fixture("countries.json"))
            body = _fixture("age_gender.json")
            if self.age_rows is not None:
                body["rows"] = self.age_rows
            return httpx2.Response(200, json=body)
        raise AssertionError(f"unexpected request {url}")

    def token_requests(self) -> int:
        return sum(1 for r in self.requests if "oauth2.googleapis.com" in str(r.url))


@pytest.fixture
def google(use_google: UseGoogle) -> FakeGoogle:
    fake = FakeGoogle()
    use_google(fake)
    return fake


@pytest.fixture
def creator_id(conn: sqlite3.Connection, org: Organization) -> int:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Selly", youtube_channel_id="UC1"))
    return creator.id


def _state(creator_id: int) -> str:
    return sign_state(creator_id, SECRET, time.time())


def _callback(client: TestClient, creator_id: int, **params: str) -> httpx2.Response:
    query = {"state": _state(creator_id), "code": "4/code", **params}
    return client.get("/api/connect/youtube/callback", params=query, follow_redirects=False)


def _rows(conn: sqlite3.Connection, creator_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM platform_connections WHERE creator_id = ? ORDER BY id", (creator_id,)
    ).fetchall()


def _secrets() -> dict[str, Any]:
    path = tokens_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _creator(conn: sqlite3.Connection, creator_id: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()


def test_start_redirects_to_google_with_two_scopes(
    client: TestClient, google: FakeGoogle, creator_id: int
) -> None:  # AC 1
    r = client.get(
        "/api/connect/youtube/start", params={"creator_id": creator_id}, follow_redirects=False
    )
    assert r.status_code == 307
    location = urlparse(r.headers["location"])
    assert location.hostname == "accounts.google.com"
    query = parse_qs(location.query)
    assert query["scope"][0].split(" ") == list(SCOPES)
    assert verify_state(query["state"][0], SECRET, time.time()) == creator_id


def test_start_unknown_creator_404(client: TestClient) -> None:
    r = client.get("/api/connect/youtube/start", params={"creator_id": 999}, follow_redirects=False)
    assert r.status_code == 404


def test_start_without_oauth_config_503(client: TestClient, creator_id: int) -> None:
    r = client.get(
        "/api/connect/youtube/start", params={"creator_id": creator_id}, follow_redirects=False
    )
    assert r.status_code == 503


def test_callback_connects_and_stores_the_verified_audience(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    google: FakeGoogle,
    creator_id: int,
) -> None:  # AC 1, AC 2
    r = _callback(client, creator_id)
    assert r.status_code == 307
    assert r.headers["location"] == PROFILE.format(id=creator_id) + "?connected=youtube"

    rows = _rows(conn, creator_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["platform"] == "youtube"
    assert row["connected_by"] == "Test Channel"
    assert all(scope in row["scopes"] for scope in SCOPES)
    assert row["connected_at"] is not None
    assert row["token_ref"] is not None
    assert row["revoked"] == 0

    creator = _creator(conn, creator_id)
    assert creator["audience_source"] == "verified"
    verified = json.loads(creator["verified_audience_json"])
    # The fixture has no 13-17 rows; 18-24 is (22.5 + 11.0) / 100.
    assert verified["age_band_shares"]["13-17"] == 0.0
    assert verified["age_band_shares"]["18-24"] == pytest.approx(0.335)

    profile = client.get(f"/api/creators/{creator_id}", headers={"X-Org-Id": str(org.id)})
    assert profile.status_code == 200
    assert profile.json()["verified_audience"]["verified_via"] == "oauth"

    assert _secrets()[row["token_ref"]]["access_token"] == ACCESS


def _cache_text() -> str:
    cache = data_dir() / "cache"
    if not cache.is_dir():
        return ""
    return "\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in cache.rglob("*") if p.is_file()
    )


def test_no_token_leaks(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    google: FakeGoogle,
    creator_id: int,
    caplog: pytest.LogCaptureFixture,
) -> None:  # AC 3
    caplog.set_level(logging.DEBUG)
    ok = _callback(client, creator_id)
    google.channel = "UC2"
    wrong = _callback(client, creator_id)
    assert ok.headers["location"].endswith("?connected=youtube")
    assert wrong.headers["location"].endswith("?connect_error=wrong_channel")
    dump = "\n".join(conn.iterdump())
    for response in (ok, wrong):
        exposed = str(dict(response.headers)) + response.text
        for secret in (ACCESS, REFRESH):
            assert secret not in exposed
    for secret in (ACCESS, REFRESH):
        assert secret not in caplog.text
        assert secret not in dump
        assert secret not in _cache_text()


def test_callback_user_cancelled(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:
    r = client.get(
        "/api/connect/youtube/callback",
        params={"state": _state(creator_id), "error": "access_denied"},
        follow_redirects=False,
    )
    assert r.status_code == 307
    assert r.headers["location"] == PROFILE.format(id=creator_id) + "?connect_error=denied"
    assert _rows(conn, creator_id) == []
    assert google.token_requests() == 0


def test_callback_missing_scope(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:
    google.scope = SCOPES[0]
    r = _callback(client, creator_id)
    assert r.headers["location"].endswith("?connect_error=denied")
    assert _rows(conn, creator_id) == []
    assert _secrets() == {}


def test_callback_wrong_channel(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:  # anti-goal: another channel's numbers
    before = dict(_creator(conn, creator_id))
    google.channel = "UC2"
    r = _callback(client, creator_id)
    assert r.headers["location"].endswith("?connect_error=wrong_channel")
    assert _rows(conn, creator_id) == []
    assert dict(_creator(conn, creator_id)) == before
    assert _secrets() == {}


def test_callback_adopts_the_channel_when_creator_has_none(
    client: TestClient, conn: sqlite3.Connection, org: Organization, google: FakeGoogle
) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Nochan", tiktok_handle="nochan"))
    r = _callback(client, creator.id)
    assert r.headers["location"].endswith("?connected=youtube")
    assert _creator(conn, creator.id)["youtube_channel_id"] == "UC1"


def test_callback_no_demographics(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:
    before = _creator(conn, creator_id)["audience_source"]
    google.age_rows = []
    r = _callback(client, creator_id)
    assert r.headers["location"].endswith("?connect_error=no_data")
    assert len(_rows(conn, creator_id)) == 1
    assert _creator(conn, creator_id)["audience_source"] == before


def test_callback_bad_state_400(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:  # anti-goal: a forged state
    payload, _, signature = _state(creator_id).partition(".")
    tampered = f"{payload}.{'0' * len(signature)}"
    for state in ("3", tampered):
        r = client.get(
            "/api/connect/youtube/callback",
            params={"state": state, "code": "4/code"},
            follow_redirects=False,
        )
        assert r.status_code == 400
    assert _rows(conn, creator_id) == []
    assert google.token_requests() == 0


def test_reconnect_revokes_the_old_connection(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:
    _callback(client, creator_id)
    first = _rows(conn, creator_id)[0]["token_ref"]
    _callback(client, creator_id)
    rows = _rows(conn, creator_id)
    assert len(rows) == 2
    assert [r["revoked"] for r in rows].count(0) == 1
    assert rows[1]["revoked"] == 0
    assert first not in _secrets()
    assert rows[1]["token_ref"] in _secrets()


def test_analytics_failure_redirects_failed(
    client: TestClient, conn: sqlite3.Connection, google: FakeGoogle, creator_id: int
) -> None:
    google.report_status = 500
    r = _callback(client, creator_id)
    assert r.headers["location"].endswith("?connect_error=failed")
    assert _rows(conn, creator_id) == []
    assert _secrets() == {}
