import json
import shutil
import sqlite3
from pathlib import Path

import httpx2
import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import cache, ingest
from app.services.content import IngestedPost
from app.services.ingest import ingest_creator, select_creators
from app.services.orgs import add_creator, create_org
from app.services.tiktok_apify import import_path
from app.services.youtube import YouTubeClient
from scripts import ingest as ingest_cli
from scripts.seed_org import DEMO_ORG_NAME
from tests.test_youtube import CHANNEL, Recorder

TIKTOK_FIXTURE = Path(__file__).parent / "fixtures" / "tiktok" / "profile.json"


def _posts(platform: str, n: int = 10) -> list[IngestedPost]:
    return [
        IngestedPost.model_validate(
            {
                "platform": platform,
                "external_id": f"{platform}-{i}",
                "url": f"https://example.com/{i}",
                "posted_at": f"2026-12-{i + 1:02d}T00:00:00Z",
                "views": 1000 * (i + 1),
                "comments_count": 10,
            }
        )
        for i in range(n)
    ]


class FakeYouTube(YouTubeClient):
    def __init__(self) -> None:
        super().__init__("KEY")
        self.resolved: list[str] = []

    def resolve_channel_id(self, handle: str) -> str | None:
        self.resolved.append(handle)
        return "UCresolved"

    def latest_videos(self, channel_id: str, limit: int = 10) -> list[IngestedPost]:
        return _posts("youtube")


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


@pytest.fixture
def fake_tiktok(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(handle: str, token: str | None, http: object = None, *, refresh: bool = False):
        return _posts("tiktok")

    monkeypatch.setattr(ingest, "latest_posts", fake)


def _row(conn: sqlite3.Connection, org: Organization, **fields: str | bool) -> sqlite3.Row:
    data = CreatorCreate.model_validate({"name": "Selly", **fields})
    creator, _ = add_creator(conn, org.id, data)
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator.id,)).fetchone()


def _status(conn: sqlite3.Connection, creator_id: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()


@pytest.mark.usefixtures("fake_tiktok")
def test_ingest_both_platforms(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_channel_id="UCx", tiktok_handle="@selly")
    report = ingest_creator(conn, row, FakeYouTube(), "TOKEN")
    assert (report.youtube, report.tiktok, report.error) == (10, 10, None)
    after = _status(conn, row["id"])
    assert after["index_status"] == "ready"
    assert after["median_views_10"] == report.median_views_10 is not None
    assert after["comments_to_views"] is not None
    count = conn.execute(
        "SELECT COUNT(*) FROM content_items WHERE creator_id = ?", (row["id"],)
    ).fetchone()
    assert count[0] == 20


def test_resolves_and_saves_channel_id(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_handle="@selly")
    yt = FakeYouTube()
    ingest_creator(conn, row, yt, None)
    assert yt.resolved == ["@selly"]
    assert _status(conn, row["id"])["youtube_channel_id"] == "UCresolved"


@pytest.mark.usefixtures("fake_tiktok")
def test_one_platform_only(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, tiktok_handle="selly")
    report = ingest_creator(conn, row, None, "TOKEN")
    assert (report.youtube, report.tiktok) == (0, 10)
    assert _status(conn, row["id"])["index_status"] == "ready"


@pytest.mark.usefixtures("fake_tiktok")
def test_missing_key_fails_creator(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_handle="@selly")
    other = add_creator(conn, org.id, CreatorCreate(name="Iorga", tiktok_handle="iorga"))[0]
    report = ingest_creator(conn, row, None, "TOKEN")
    assert report.error == "YOUTUBE_API_KEY is not set"
    failed = _status(conn, row["id"])
    assert (failed["index_status"], failed["index_error"]) == (
        "failed",
        "YOUTUBE_API_KEY is not set",
    )
    other_row = _status(conn, other.id)
    assert ingest_creator(conn, other_row, None, "TOKEN").error is None
    assert _status(conn, other.id)["index_status"] == "ready"


def test_select_creators(conn: sqlite3.Connection, org: Organization) -> None:
    add_creator(conn, org.id, CreatorCreate(name="Selly"))
    add_creator(conn, org.id, CreatorCreate(name="Watcher", is_roster=False))
    other = create_org(conn, "Other Org")
    add_creator(conn, other.id, CreatorCreate(name="Elsewhere"))
    assert [r["name"] for r in select_creators(conn, org.id, ["selly"])] == ["Selly"]
    with pytest.raises(ValueError, match="unknown creator: Nobody"):
        select_creators(conn, org.id, ["Nobody"])
    assert [r["name"] for r in select_creators(conn, org.id, [], roster=True)] == ["Selly"]
    assert [r["name"] for r in select_creators(conn, org.id, [], watchlist=True)] == ["Watcher"]
    both = select_creators(conn, org.id, ["Selly"], roster=True, watchlist=True)
    assert [r["name"] for r in both] == ["Selly", "Watcher"]


def test_second_run_no_external_calls(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_channel_id=CHANNEL, tiktok_handle="selly")
    items = json.loads(TIKTOK_FIXTURE.read_text(encoding="utf-8"))
    tiktok_calls: list[httpx2.Request] = []

    def apify(request: httpx2.Request) -> httpx2.Response:
        tiktok_calls.append(request)
        return httpx2.Response(201, json=items)

    tiktok_http = httpx2.Client(transport=httpx2.MockTransport(apify))
    first_yt = Recorder()
    first = ingest_creator(
        conn, row, YouTubeClient("KEY", first_yt.client()), "T", http=tiktok_http
    )
    assert (first.youtube, first.tiktok, first.error) == (10, 10, None)
    assert cache.stats.misses == 4 and len(first_yt.requests) == 3 and len(tiktok_calls) == 1

    cache.reset_stats()
    tiktok_calls.clear()
    second_yt = Recorder()
    second = ingest_creator(
        conn, row, YouTubeClient("KEY", second_yt.client()), "T", http=tiktok_http
    )
    assert (second.youtube, second.tiktok) == (10, 10)
    assert cache.stats.misses == 0
    assert second_yt.requests == [] and tiktok_calls == []


def test_cli_takes_names(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ingest_cli, "load_env", lambda: None)
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    demo = create_org(conn, DEMO_ORG_NAME)
    add_creator(conn, demo.id, CreatorCreate(name="Selly", tiktok_handle="@selly"))
    path = import_path("selly")
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(TIKTOK_FIXTURE, path)
    assert ingest_cli.main(["selly"]) == 0
    out = capsys.readouterr().out
    assert "Selly" in out and "external calls: 0" in out
    assert ingest_cli.main(["Nobody"]) == 1


def test_unexpected_exception_fails_only_that_creator(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(handle: str, token: str | None, http: object = None, *, refresh: bool = False):
        raise json.JSONDecodeError("bad", "", 0)

    monkeypatch.setattr(ingest, "latest_posts", boom)
    row = _row(conn, org, tiktok_handle="selly")
    report = ingest_creator(conn, row, None, "TOKEN")
    assert report.error is not None
    assert _status(conn, row["id"])["index_status"] == "failed"


@pytest.mark.usefixtures("fake_tiktok")
def test_youtube_failure_still_tries_tiktok(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_handle="@selly", tiktok_handle="selly")
    report = ingest_creator(conn, row, None, "TOKEN")
    assert report.error == "YOUTUBE_API_KEY is not set"
    assert report.tiktok == 10
    assert _status(conn, row["id"])["index_status"] == "failed"
    assert _status(conn, row["id"])["median_views_10"] is not None
