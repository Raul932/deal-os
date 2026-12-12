import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services.google_oauth import SCOPES, OAuthConfig, TokenSet
from app.services.orgs import add_creator
from app.services.token_store import load_tokens, save_tokens
from app.services.youtube_sync import resync_creator

FIXTURES = Path(__file__).parent / "fixtures" / "youtube_analytics"
CFG = OAuthConfig("cid", "csecret", "http://x/cb")
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Google:
    def __init__(self, refresh_status: int = 200) -> None:
        self.refresh_status = refresh_status
        self.bearers: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            if self.refresh_status != 200:
                return httpx2.Response(
                    self.refresh_status,
                    json={
                        "error": "invalid_grant" if self.refresh_status == 400 else "backend_error"
                    },
                )
            return httpx2.Response(
                200,
                json={"access_token": "ya29.NEW", "expires_in": 3599, "scope": " ".join(SCOPES)},
            )
        self.bearers.append(request.headers["authorization"])
        if request.url.params.get("dimensions") == "country":
            return httpx2.Response(200, json=_fixture("countries.json"))
        return httpx2.Response(200, json=_fixture("age_gender.json"))


def _setup(conn: sqlite3.Connection, org: Organization, expires_at: float) -> tuple[int, str]:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Selly", youtube_channel_id="UC1"))
    ref = save_tokens(TokenSet("ya29.OLD", "1//R", expires_at, " ".join(SCOPES)), "UC1")
    conn.execute(
        "INSERT INTO platform_connections (creator_id, platform, token_ref, connected_at)"
        " VALUES (?, 'youtube', ?, 'x')",
        (creator.id, ref),
    )
    conn.execute(
        "UPDATE creators SET audience_source = 'verified', verified_audience_json = ?",
        (
            '{"source":"verified","verified_via":"oauth","age_band_shares":{"13-17":0.1},'
            '"country_shares":{},"language_mix":{}}',
        ),
    )
    conn.commit()
    return creator.id, ref


def _run(conn: sqlite3.Connection, creator_id: int, google: Google) -> str:
    http = httpx2.Client(transport=httpx2.MockTransport(google))
    return resync_creator(conn, creator_id, CFG, http, NOW)


def test_expired_access_token_is_refreshed_and_stored(
    conn: sqlite3.Connection, org: Organization
) -> None:
    creator_id, ref = _setup(conn, org, NOW.timestamp() - 10)
    google = Google()
    assert _run(conn, creator_id, google) == "synced"
    assert google.bearers and set(google.bearers) == {"Bearer ya29.NEW"}
    stored = load_tokens(ref)
    assert stored is not None and stored.access_token == "ya29.NEW"
    assert stored.refresh_token == "1//R"
    row = conn.execute("SELECT last_sync, last_error FROM platform_connections").fetchone()
    assert row["last_sync"] == NOW.isoformat() and row["last_error"] is None


def test_a_fresh_access_token_is_used_as_is(conn: sqlite3.Connection, org: Organization) -> None:
    creator_id, _ = _setup(conn, org, NOW.timestamp() + 3000)
    google = Google(refresh_status=400)  # would fail if a refresh were attempted
    assert _run(conn, creator_id, google) == "synced"
    assert set(google.bearers) == {"Bearer ya29.OLD"}


def test_revoked_grant_marks_the_connection_and_drops_the_stale_audience(
    conn: sqlite3.Connection, org: Organization
) -> None:
    creator_id, ref = _setup(conn, org, NOW.timestamp() - 10)
    assert _run(conn, creator_id, Google(refresh_status=400)) == "revoked"
    row = conn.execute("SELECT revoked, last_error FROM platform_connections").fetchone()
    assert row["revoked"] == 1 and row["last_error"] == "access_revoked"
    creator = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
    assert creator["verified_audience_json"] is None
    assert creator["audience_source"] is None
    assert load_tokens(ref) is None


def test_revocation_falls_back_to_the_estimate(conn: sqlite3.Connection, org: Organization) -> None:
    creator_id, _ = _setup(conn, org, NOW.timestamp() - 10)
    conn.execute(
        "UPDATE creators SET estimated_audience_json = ?",
        (
            '{"source":"estimated","age_band_shares":{"18-24":1.0},"country_shares":{"RO":1.0},'
            '"language_mix":{}}',
        ),
    )
    conn.commit()
    assert _run(conn, creator_id, Google(refresh_status=400)) == "revoked"
    creator = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
    assert creator["audience_source"] == "estimated"
    assert json.loads(creator["audience_age_json"]) == {"18-24": 1.0}


def test_other_refresh_failure_changes_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    creator_id, _ = _setup(conn, org, NOW.timestamp() - 10)
    assert _run(conn, creator_id, Google(refresh_status=500)) == "failed"
    assert conn.execute("SELECT revoked FROM platform_connections").fetchone()[0] == 0
    assert conn.execute("SELECT audience_source FROM creators").fetchone()[0] == "verified"


def test_no_connection(conn: sqlite3.Connection, org: Organization) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Nobody"))
    assert _run(conn, creator.id, Google()) == "not_connected"


@pytest.mark.parametrize("status", [400])
def test_refresh_never_logs_tokens(
    conn: sqlite3.Connection, org: Organization, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    creator_id, _ = _setup(conn, org, NOW.timestamp() - 10)
    _run(conn, creator_id, Google(refresh_status=status))
    assert "1//R" not in caplog.text and "ya29" not in caplog.text
