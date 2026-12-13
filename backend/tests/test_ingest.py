import json
import shutil
import sqlite3
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import httpx2
import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import avatars, cache, ingest
from app.services.content import IngestedPost
from app.services.ingest import ingest_creator, select_creators
from app.services.instagram_import import import_path as instagram_import_path
from app.services.instagram_import import profiles_path
from app.services.orgs import add_creator, create_org
from app.services.tiktok_apify import import_path
from app.services.youtube import ChannelStats, YouTubeClient
from app.services.youtube_paid import paid_import_path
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


@pytest.fixture(autouse=True)
def no_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The picture step (#207) is a no-op here, so these tests make no request for it and
    keep their call counts. The picture tests at the end put the real step back."""

    def none(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(ingest, "ensure_picture", none)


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
    assert (first.youtube, first.tiktok, first.error) == (10, len(items), None)
    assert cache.stats.misses == 4 and len(first_yt.requests) == 3 and len(tiktok_calls) == 1

    cache.reset_stats()
    tiktok_calls.clear()
    second_yt = Recorder()
    second = ingest_creator(
        conn, row, YouTubeClient("KEY", second_yt.client()), "T", http=tiktok_http
    )
    assert (second.youtube, second.tiktok) == (10, len(items))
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


def _video(vid: str, paid: bool = False) -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id=vid,
        url=f"https://www.youtube.com/watch?v={vid}",
        posted_at="2026-12-01T00:00:00Z",
        views=100,
        comments_count=1,
        is_sponsored=paid,
    )


class FlagYouTube(FakeYouTube):
    """Latest uploads are a, b, c; `videos()` knows a few more IDs and records each call. The
    API declares paid placement for the IDs in `api_paid`."""

    def __init__(self, known: tuple[str, ...] = (), api_paid: tuple[str, ...] = ()) -> None:
        super().__init__()
        self.known = known
        self.api_paid = api_paid
        self.asked: list[list[str]] = []

    def latest_videos(self, channel_id: str, limit: int = 50) -> list[IngestedPost]:
        return [_video(v, v in self.api_paid) for v in ("a", "b", "c")]

    def videos(self, ids: Sequence[str]) -> list[IngestedPost]:
        self.asked.append(list(ids))
        return [_video(v, v in self.api_paid) for v in ids if v in self.known]


def _flags(handle: str, rows: list[dict[str, object]]) -> None:
    path = paid_import_path(handle)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows), encoding="utf-8")


def _sponsored(conn: sqlite3.Connection, creator_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT external_id, is_sponsored FROM content_items WHERE creator_id = ?"
        " AND platform = 'youtube'",
        (creator_id,),
    ).fetchall()
    return {r["external_id"]: r["is_sponsored"] for r in rows}


def test_youtube_flags_mark_sponsored(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@Theo.")
    _flags(
        "theo", [{"videoId": "b", "paidPromotion": True}, {"videoId": "c", "paidPromotion": False}]
    )
    yt = FlagYouTube()
    report = ingest_creator(conn, row, yt, None)
    assert report.error is None
    assert _sponsored(conn, row["id"]) == {"a": 0, "b": 1, "c": 0}
    assert yt.asked == []


def test_flagged_video_outside_latest_is_fetched(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@theo")
    _flags(
        "theo",
        [{"videoId": "old", "paidPromotion": True}, {"videoId": "x", "paidPromotion": False}],
    )
    yt = FlagYouTube(known=("old",))
    ingest_creator(conn, row, yt, None)
    assert yt.asked == [["old"]]
    assert _sponsored(conn, row["id"]) == {"a": 0, "b": 0, "c": 0, "old": 1}


def test_flagged_video_missing_from_api_is_skipped(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@theo")
    _flags("theo", [{"videoId": "deleted", "paidPromotion": True}])
    yt = FlagYouTube()
    report = ingest_creator(conn, row, yt, None)
    assert (report.error, report.youtube) == (None, 3)
    assert _sponsored(conn, row["id"]) == {"a": 0, "b": 0, "c": 0}


def test_api_paid_flag_marks_sponsored_without_a_chrome_file(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@theo")
    report = ingest_creator(conn, row, FlagYouTube(api_paid=("b",)), None)
    assert report.error is None
    assert _sponsored(conn, row["id"]) == {"a": 0, "b": 1, "c": 0}


def test_chrome_flag_is_a_fallback_for_the_api_flag(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """Paid = API true OR Chrome true: a Chrome `false` never clears an API `true`."""
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@theo")
    _flags(
        "theo", [{"videoId": "a", "paidPromotion": True}, {"videoId": "b", "paidPromotion": False}]
    )
    ingest_creator(conn, row, FlagYouTube(api_paid=("b",)), None)
    assert _sponsored(conn, row["id"]) == {"a": 1, "b": 1, "c": 0}


INSTAGRAM_FIXTURE = Path(__file__).parent / "fixtures" / "instagram" / "profile.json"


def test_instagram_handle_without_file_indexes_ok(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _row(conn, org, instagram_handle="@nofile")
    report = ingest_creator(conn, row, None, None)
    assert (report.instagram, report.error) == (0, None)
    assert _status(conn, row["id"])["index_status"] == "ready"


def test_ingest_instagram_twice_same_rows(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, instagram_handle="@AlinaEremia")
    path = instagram_import_path("alinaeremia")
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(INSTAGRAM_FIXTURE, path)
    first = ingest_creator(conn, row, None, None)
    second = ingest_creator(conn, row, None, None)
    assert (first.instagram, second.instagram, second.error) == (6, 6, None)
    rows = conn.execute(
        "SELECT COUNT(*), SUM(is_sponsored) FROM content_items WHERE creator_id = ?"
        " AND platform = 'instagram'",
        (row["id"],),
    ).fetchone()
    assert tuple(rows) == (6, 2)
    # Reel views count toward the median.
    assert _status(conn, row["id"])["median_views_10"] is not None


def _flags_file(key: str, content: str) -> Path:
    path = paid_import_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_malformed_paid_flags_file_keeps_the_videos(  # S4
    conn: sqlite3.Connection, org: Organization, data: Path
) -> None:
    _flags_file("selly", '[{"videoId": "youtube-1", "paidPromotion": tr')
    row = _row(conn, org, youtube_channel_id="UCx", youtube_handle="@selly")
    report = ingest_creator(conn, row, FakeYouTube(), None)
    assert (report.youtube, report.error) == (10, None)
    assert len(report.warnings) == 1 and "selly.json" in report.warnings[0]
    assert _status(conn, row["id"])["index_status"] == "ready"


def test_paid_flags_found_by_channel_id(  # S6
    conn: sqlite3.Connection, org: Organization, data: Path
) -> None:
    _flags_file("UCchan", json.dumps([{"videoId": "youtube-2", "paidPromotion": True}]))
    row = _row(conn, org, youtube_channel_id="UCchan")
    ingest_creator(conn, row, FakeYouTube(), None)
    sponsored = conn.execute(
        "SELECT external_id FROM content_items WHERE is_sponsored = 1"
    ).fetchall()
    assert [r["external_id"] for r in sponsored] == ["youtube-2"]


def test_instagram_malformed_file_is_reported_and_other_platforms_ingest(  # S4
    conn: sqlite3.Connection, org: Organization, data: Path
) -> None:
    path = instagram_import_path("@selly_ig")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe not utf-8")
    row = _row(conn, org, youtube_channel_id="UCx", instagram_handle="@selly_ig")
    report = ingest_creator(conn, row, FakeYouTube(), None)
    assert (report.youtube, report.instagram, report.error) == (10, 0, None)
    assert "not UTF-8" in report.warnings[0]


def test_demo_mode_uses_the_cached_ten_upload_request(  # S1
    conn: sqlite3.Connection, org: Organization, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = Recorder()
    YouTubeClient("KEY", rec.client()).latest_videos(CHANNEL, 10)  # cached before #93
    monkeypatch.setenv("DEMO_MODE", "1")
    offline = Recorder(lambda _: httpx2.Response(500))
    row = _row(conn, org, youtube_channel_id=CHANNEL)
    posts = ingest.fetch_youtube_posts(conn, row, YouTubeClient("KEY", offline.client()))
    assert len(posts) == 10
    assert offline.requests == []


def test_ingest_stores_instagram_stories_with_screenshots(  # #114
    conn: sqlite3.Connection, org: Organization
) -> None:
    from app.config import data_dir
    from app.services.story_import import import_path as story_import_path

    row = _row(conn, org, instagram_handle="@AndraGogan")
    path = story_import_path("instagram", "andragogan")
    path.parent.mkdir(parents=True, exist_ok=True)
    url = "https://www.instagram.com/stories/andragogan/{}/"
    story: dict[str, str | bool] = {
        "takenAt": "2026-12-11T18:20:00+02:00",
        "capturedAt": "2026-12-12T09:05:00+02:00",
        "paidPartnershipLabel": True,
        "partnerBrand": "lidlromania",
        "adDecision": "paid",
        "adReason": "Paid partnership label",
    }
    items = [{**story, "storyId": sid, "url": url.format(sid)} for sid in ("1", "2")]
    path.write_text(json.dumps(items), encoding="utf-8")
    shot = data_dir() / "imports" / "chrome" / "instagram" / "screens" / "story-1.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(b"\x89PNG")
    report = ingest_creator(conn, row, None, None)
    assert (report.stories, report.error) == (1, None)
    assert any("story 2: no screenshot" in w for w in report.warnings)
    sql = "SELECT external_id, is_story, captured_at FROM content_items WHERE creator_id = ?"
    stored = conn.execute(sql, (row["id"],)).fetchall()
    assert [tuple(r) for r in stored] == [("story-1", 1, "2026-12-12T09:05:00+02:00")]
    # A new export of the same story overwrites the capture time (#164).
    items[0]["capturedAt"] = "2026-12-13T00:00:08.307Z"
    path.write_text(json.dumps(items), encoding="utf-8")
    ingest_creator(conn, row, None, None)
    [again] = conn.execute(sql, (row["id"],)).fetchall()
    assert again["captured_at"] == "2026-12-13T00:00:08.307000+00:00"
    # A re-export without a usable capturedAt keeps the known value.
    for later in (None, "not a time"):
        if later is None:
            del items[0]["capturedAt"]
        else:
            items[0]["capturedAt"] = later
        path.write_text(json.dumps(items), encoding="utf-8")
        ingest_creator(conn, row, None, None)
        [kept] = conn.execute(sql, (row["id"],)).fetchall()
        assert kept["captured_at"] == "2026-12-13T00:00:08.307000+00:00"


def test_instagram_followers_from_profiles_file(  # #114
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _row(conn, org, instagram_handle="@GinaPistol")
    path = profiles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            [
                {"handle": "@ginapistol", "followers": 1_200_000, "capturedAt": "2026-12-12"},
                {"handle": "other", "followers": 5},
            ]
        ),
        encoding="utf-8",
    )
    ingest_creator(conn, row, None, None)
    assert _status(conn, row["id"])["instagram_followers"] == 1_200_000


def test_instagram_followers_unknown_stay_null(conn: sqlite3.Connection, org: Organization) -> None:
    row = _row(conn, org, instagram_handle="@nobody")
    ingest_creator(conn, row, None, None)
    assert _status(conn, row["id"])["instagram_followers"] is None


# The profile picture (#207).


class PictureYouTube(FakeYouTube):
    """A channel whose avatar is a YouTube picture URL."""

    def channel_stats(self, ids: Sequence[str], day: date) -> dict[str, ChannelStats]:
        avatar = "https://yt3.ggpht.com/abc=s88-c-k-c0x00ffffff-no-rj"
        return {i: ChannelStats(i, "Selly", None, avatar, 1000, "RO") for i in ids}


@pytest.mark.usefixtures("fake_tiktok")
def test_ingest_stores_the_picture(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "ensure_picture", avatars.ensure_picture)
    row = _row(conn, org, youtube_channel_id="UCx", tiktok_handle="@selly")
    images = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, content=b"\xff\xd8\xff", headers={"content-type": "image/jpeg"}
            )
        )
    )
    report = ingest_creator(conn, row, PictureYouTube(), "TOKEN", http=images)
    assert report.error is None
    assert _status(conn, row["id"])["avatar_url"] == f"/media/avatars/{row['id']}.jpg"


@pytest.mark.usefixtures("fake_tiktok")
def test_picture_failure_is_a_warning_only(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(ingest, "ensure_picture", boom)
    row = _row(conn, org, youtube_channel_id="UCx", tiktok_handle="@selly")
    report = ingest_creator(conn, row, FakeYouTube(), "TOKEN")
    assert report.error is None
    assert any(w.startswith("picture:") for w in report.warnings)
    after = _status(conn, row["id"])
    assert after["index_status"] != "failed"
    assert after["avatar_url"] is None


@pytest.mark.usefixtures("fake_tiktok")
def test_picture_step_runs_after_the_tiktok_step_without_refreshing_it(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []

    def latest(handle: str, token: str | None, http: object = None, *, refresh: bool = False):
        order.append("tiktok")
        return _posts("tiktok")

    def picture(*args: object, **kwargs: object) -> None:
        order.append(f"picture refresh={kwargs.get('refresh')}")

    monkeypatch.setattr(ingest, "latest_posts", latest)
    monkeypatch.setattr(ingest, "ensure_picture", picture)
    row = _row(conn, org, tiktok_handle="@selly")
    ingest_creator(conn, row, None, "TOKEN", refresh=True)
    assert order == ["tiktok", "picture refresh=True"]
