import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.services import cache
from app.services.youtube import YouTubeClient, YouTubeError

FIXTURES = Path(__file__).parent / "fixtures" / "youtube"
CHANNEL = "UCtestchannel000000000001"


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Recorder:
    """A MockTransport handler that serves the fixtures and records each request."""

    def __init__(self, override: Callable[[httpx2.Request], httpx2.Response] | None = None):
        self.requests: list[httpx2.Request] = []
        self.override = override

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.override:
            return self.override(request)
        path = request.url.path
        params = request.url.params
        if path.endswith("/channels"):
            if "forHandle" in params:
                name = "channels_handle.json"
            elif params.get("part") == "snippet":
                name = "channels_snippet.json"
            else:
                name = "channels_uploads.json"
        elif path.endswith("/playlistItems"):
            name = "playlist_items.json"
        elif path.endswith("/videos"):
            name = "videos_most_popular.json" if "chart" in params else "videos.json"
        else:
            return httpx2.Response(404)
        return httpx2.Response(200, json=_fixture(name))

    def client(self) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(self))


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


def test_latest_videos_maps_fields() -> None:
    rec = Recorder()
    posts = YouTubeClient("KEY", rec.client()).latest_videos(CHANNEL)
    assert len(posts) == 10
    first = posts[0]
    assert first.platform == "youtube"
    assert first.external_id == "vid00000000"
    assert first.url == "https://www.youtube.com/watch?v=vid00000000"
    assert first.title == "Vlog 0 — Mulțumesc 🔥"
    assert first.caption == "Descriere 0: ș ț #vlog"
    assert first.posted_at == "2026-12-10T18:00:00Z"
    assert first.views == 10000
    assert first.comments_count == 40
    assert first.cover_image_url == "https://i.ytimg.com/vi/vid00000000/hqdefault.jpg"
    assert first.is_sponsored is False


def test_comments_disabled_is_none() -> None:
    posts = YouTubeClient("KEY", Recorder().client()).latest_videos(CHANNEL)
    assert posts[3].comments_count is None
    assert posts[3].views == 40000


def test_only_three_endpoints() -> None:
    rec = Recorder()
    yt = YouTubeClient("KEY", rec.client())
    yt.resolve_channel_id("@selly")
    yt.latest_videos(CHANNEL)
    paths = {r.url.path for r in rec.requests}
    assert paths <= {"/youtube/v3/channels", "/youtube/v3/playlistItems", "/youtube/v3/videos"}
    videos = [r for r in rec.requests if r.url.path.endswith("/videos")]
    assert len(videos) == 1
    assert videos[0].url.params["id"] == ",".join(f"vid{i:08d}" for i in range(10))


def test_second_client_hits_cache() -> None:
    YouTubeClient("KEY", Recorder().client()).latest_videos(CHANNEL)
    rec = Recorder()
    assert len(YouTubeClient("KEY", rec.client()).latest_videos(CHANNEL)) == 10
    assert rec.requests == []


def test_cache_files_hold_no_key(tmp_path: Path) -> None:
    YouTubeClient("SECRET", Recorder().client()).latest_videos(CHANNEL)
    for path in (tmp_path / "cache").rglob("*.json"):
        assert "SECRET" not in path.read_text(encoding="utf-8")


def test_resolve_handle() -> None:
    rec = Recorder()
    assert YouTubeClient("KEY", rec.client()).resolve_channel_id("@selly") == CHANNEL
    assert rec.requests[0].url.params["forHandle"] == "selly"
    empty = Recorder(lambda _: httpx2.Response(200, json={"items": []}))
    assert YouTubeClient("KEY", empty.client()).resolve_channel_id("nobody") is None


def test_error_hides_key() -> None:
    rec = Recorder(lambda _: httpx2.Response(403, json={"error": {"code": 403}}))
    with pytest.raises(YouTubeError) as info:
        YouTubeClient("SECRET", rec.client()).latest_videos(CHANNEL)
    assert "SECRET" not in str(info.value)
    assert "403" in str(info.value)
    assert "channels" in str(info.value)


def test_no_uploads_returns_empty() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/channels"):
            return httpx2.Response(200, json=_fixture("channels_uploads.json"))
        return httpx2.Response(200, json={"items": []})

    assert YouTubeClient("KEY", Recorder(handler).client()).latest_videos(CHANNEL) == []


def test_key_is_sent_in_header_not_url() -> None:
    rec = Recorder()
    YouTubeClient("SECRET", rec.client()).latest_videos(CHANNEL)
    assert all("SECRET" not in str(r.url) for r in rec.requests)
    assert all(r.headers["X-Goog-Api-Key"] == "SECRET" for r in rec.requests)


def test_non_json_body_raises_youtube_error() -> None:
    rec = Recorder(lambda _: httpx2.Response(200, text="<html>"))
    with pytest.raises(YouTubeError, match="not JSON"):
        YouTubeClient("KEY", rec.client()).latest_videos(CHANNEL)


def _comments_rec(status: int = 200, body: Any = None) -> Recorder:
    def serve(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status, json=_fixture("comment_threads.json") if body is None else body
        )

    return Recorder(serve)


def _error(reason: str) -> dict[str, Any]:
    return {"error": {"code": 403, "errors": [{"reason": reason}]}}


def test_top_comments_parses_fixture() -> None:
    rec = _comments_rec()
    comments = YouTubeClient("KEY", rec.client()).top_comments("vid00000000")
    assert [c.id for c in comments] == ["Ugthread0000", "Ugthread0001", "Ugthread0002"]
    assert [c.rank for c in comments] == [0, 1, 2]
    assert [c.like_count for c in comments] == [512, 87, 3]
    assert comments[0].text == "Cel mai tare vlog, sunt din Iași 🔥"
    assert {c.video_id for c in comments} == {"vid00000000"}
    (request,) = rec.requests
    assert request.url.path.endswith("/commentThreads")
    assert request.url.params["order"] == "relevance"
    assert request.url.params["maxResults"] == "100"
    assert request.url.params["videoId"] == "vid00000000"
    assert request.url.params["textFormat"] == "plainText"


def test_top_comments_cached_second_call_no_request() -> None:
    rec = _comments_rec()
    yt = YouTubeClient("KEY", rec.client())
    first = yt.top_comments("vid00000000")
    assert yt.top_comments("vid00000000") == first
    assert len(rec.requests) == 1


def test_top_comments_disabled_is_empty_and_cached() -> None:
    rec = _comments_rec(403, _error("commentsDisabled"))
    yt = YouTubeClient("KEY", rec.client())
    assert yt.top_comments("vid00000000") == []
    assert yt.top_comments("vid00000000") == []
    assert len(rec.requests) == 1


def test_top_comments_404_is_empty() -> None:
    rec = _comments_rec(404, {"error": {"code": 404, "errors": [{"reason": "videoNotFound"}]}})
    assert YouTubeClient("KEY", rec.client()).top_comments("gone") == []


def test_top_comments_other_403_raises() -> None:
    rec = _comments_rec(403, _error("quotaExceeded"))
    yt = YouTubeClient("KEY", rec.client())
    with pytest.raises(YouTubeError, match="commentThreads returned 403"):
        yt.top_comments("vid00000000")
    with pytest.raises(YouTubeError):
        yt.top_comments("vid00000000")
    assert len(rec.requests) == 2


DAY = date(2026, 12, 12)


def test_trending_maps_positions_and_handles() -> None:
    rec = Recorder()
    videos = YouTubeClient("KEY", rec.client()).trending(DAY)
    assert [v.position for v in videos] == list(range(1, 9))
    assert videos[0].video_id == "trendvid0001"
    assert videos[0].url == "https://www.youtube.com/watch?v=trendvid0001"
    assert videos[3].channel_id == "UCoutsideone0000000000004"
    assert videos[3].channel_title == "Outside One"
    assert videos[3].channel_handle == "@outsideone"
    assert videos[3].avatar_url == "https://yt3.ggpht.com/UCoutsideone0000000000004=s88"
    assert videos[2].channel_handle is None  # no customUrl
    chart = next(r for r in rec.requests if r.url.path.endswith("/videos"))
    assert dict(chart.url.params) == {
        "part": "snippet",
        "chart": "mostPopular",
        "regionCode": "RO",
        "maxResults": "50",
    }
    channels = next(r for r in rec.requests if r.url.path.endswith("/channels"))
    assert channels.url.params["part"] == "snippet"
    assert len(channels.url.params["id"].split(",")) == 7  # one per distinct channel


def test_trending_is_cached_per_day() -> None:
    rec = Recorder()
    yt = YouTubeClient("KEY", rec.client())
    yt.trending(DAY)
    yt.trending(DAY)
    assert len(rec.requests) == 2
    yt.trending(date(2026, 12, 13))
    assert len(rec.requests) == 4
    assert all("day" not in r.url.params for r in rec.requests)


def test_trending_never_calls_search() -> None:
    rec = Recorder()
    YouTubeClient("KEY", rec.client()).trending(DAY)
    assert all(r.url.path.endswith(("/videos", "/channels")) for r in rec.requests)


def test_videos_by_id_chunks_of_fifty_in_given_order() -> None:
    rec = Recorder()
    ids = ["vid00000003", "gone0000000", "vid00000001"] + [f"x{i:010d}" for i in range(50)]
    posts = YouTubeClient("KEY", rec.client()).videos(ids)
    assert [p.external_id for p in posts] == ["vid00000003", "vid00000001"]
    calls = [r for r in rec.requests if r.url.path.endswith("/videos")]
    assert [len(r.url.params["id"].split(",")) for r in calls] == [50, 3]


def test_latest_videos_asks_for_fifty() -> None:
    rec = Recorder()
    YouTubeClient("KEY", rec.client()).latest_videos(CHANNEL)
    page = next(r for r in rec.requests if r.url.path.endswith("/playlistItems"))
    assert page.url.params["maxResults"] == "50"


def test_cache_key_of_the_ten_upload_request_is_unchanged(tmp_path: Path) -> None:  # S1
    """Demo data cached before #93 asked for 10 uploads: that request keeps its key."""
    YouTubeClient("KEY", Recorder().client()).latest_videos(CHANNEL, 10)
    legacy = (
        "c8b25eefb0bea9448a108bcc04ebfeeb3e6b06e07fc48910c580f660a009492c"  # recorded before #93
    )
    assert (tmp_path / "cache" / "youtube" / f"{legacy}.json").is_file()


def test_video_returns_post_and_channel() -> None:
    rec = Recorder(lambda _: httpx2.Response(200, json=_fixture("video.json")))
    meta = YouTubeClient("KEY", rec.client()).video("dQw4w9WgXcQ")
    assert meta is not None
    assert meta.post.external_id == "dQw4w9WgXcQ"
    assert meta.post.title == "Vlog la mare #ad"
    assert meta.post.caption == "Multumim Red Bull pentru sustinere"
    assert meta.post.posted_at == "2026-12-10T18:00:00Z"
    assert meta.channel_id == "UC1"
    (request,) = rec.requests
    assert request.url.path.endswith("/videos")
    assert request.url.params["part"] == "snippet,statistics,paidProductPlacementDetails"
    assert request.url.params["id"] == "dQw4w9WgXcQ"


def test_video_missing_returns_none() -> None:
    rec = Recorder(lambda _: httpx2.Response(200, json={"items": []}))
    assert YouTubeClient("KEY", rec.client()).video("dQw4w9WgXcQ") is None


def _paid_videos(request: httpx2.Request) -> httpx2.Response:
    """videos.list: `yes` declares paid placement, `no` declares none, `unset` omits it."""
    details: dict[str, dict[str, dict[str, bool]]] = {
        "yes": {"paidProductPlacementDetails": {"hasPaidProductPlacement": True}},
        "no": {"paidProductPlacementDetails": {"hasPaidProductPlacement": False}},
        "unset": {},
    }
    items = [
        {"id": vid, "snippet": {"title": vid}, "statistics": {}, **details[vid]}
        for vid in request.url.params["id"].split(",")
    ]
    return httpx2.Response(200, json={"items": items})


def test_videos_read_the_paid_placement_flag() -> None:
    rec = Recorder(_paid_videos)
    posts = YouTubeClient("KEY", rec.client()).videos(["yes", "no", "unset"])
    assert [p.is_sponsored for p in posts] == [True, False, False]
    (request,) = rec.requests
    assert "paidProductPlacementDetails" in request.url.params["part"].split(",")


def test_video_reads_the_paid_placement_flag() -> None:
    rec = Recorder(_paid_videos)
    meta = YouTubeClient("KEY", rec.client()).video("yes")
    assert meta is not None and meta.post.is_sponsored is True
    (request,) = rec.requests
    assert "paidProductPlacementDetails" in request.url.params["part"].split(",")


# --- Future Stars: search and channel stats ------------------------------------------------

SEARCH_BODY: dict[str, Any] = {
    "items": [
        {
            "id": {"kind": "youtube#video", "videoId": "srchvid0001"},
            "snippet": {
                "channelId": "UCnewcreator00000000001",
                "channelTitle": "Creator Nou",
                "title": "Vlog din București",
                "description": "ce faceți fraților",
            },
        },
        {"id": {"kind": "youtube#channel", "channelId": "UCskip"}, "snippet": {}},
    ]
}
STATS_BODY: dict[str, Any] = {
    "items": [
        {
            "id": "UCnewcreator00000000001",
            "snippet": {
                "title": "Creator Nou",
                "customUrl": "@creatornou",
                "country": "RO",
                "thumbnails": {"default": {"url": "https://yt3.ggpht.com/new=s88"}},
            },
            "statistics": {"subscriberCount": "42000", "hiddenSubscriberCount": False},
        },
        {
            "id": "UChidden0000000000000002",
            "snippet": {"title": "Ascuns"},
            "statistics": {"hiddenSubscriberCount": True},
        },
    ]
}


def _search_handler(request: httpx2.Request) -> httpx2.Response:
    if request.url.path.endswith("/search"):
        return httpx2.Response(200, json=SEARCH_BODY)
    if request.url.path.endswith("/channels"):
        return httpx2.Response(200, json=STATS_BODY)
    return httpx2.Response(404)


def test_search_recent_params() -> None:
    rec = Recorder(_search_handler)
    hits = YouTubeClient("KEY", rec.client()).search_recent("vlog", DAY, 30, 25)
    request = rec.requests[0]
    assert request.url.path.endswith("/search")
    params = dict(request.url.params)
    assert params["regionCode"] == "RO"
    assert params["relevanceLanguage"] == "ro"
    assert params["order"] == "viewCount"
    assert params["type"] == "video"
    assert params["q"] == "vlog"
    assert params["maxResults"] == "25"
    assert params["publishedAfter"] == "2026-11-12T00:00:00Z"
    assert len(hits) == 1  # the channel result is skipped
    hit = hits[0]
    assert (hit.video_id, hit.channel_id, hit.channel_title) == (
        "srchvid0001",
        "UCnewcreator00000000001",
        "Creator Nou",
    )
    assert hit.title == "Vlog din București" and hit.description == "ce faceți fraților"
    assert hit.url == "https://www.youtube.com/watch?v=srchvid0001"


def test_search_recent_cached_per_day() -> None:
    rec = Recorder(_search_handler)
    yt = YouTubeClient("KEY", rec.client())
    yt.search_recent("vlog", DAY, 30, 25)
    yt.search_recent("vlog", DAY, 30, 25)
    assert len(rec.requests) == 1
    yt.search_recent("vlog", date(2026, 12, 13), 30, 25)
    assert len(rec.requests) == 2


def test_channel_stats_parses() -> None:
    rec = Recorder(_search_handler)
    stats = YouTubeClient("KEY", rec.client()).channel_stats(["UCnewcreator00000000001"], DAY)
    assert rec.requests[0].url.params["part"] == "snippet,statistics"
    s = stats["UCnewcreator00000000001"]
    assert (s.title, s.handle, s.country, s.subscribers) == (
        "Creator Nou",
        "@creatornou",
        "RO",
        42000,
    )
    assert s.avatar_url == "https://yt3.ggpht.com/new=s88"


def test_channel_stats_cached_per_day() -> None:
    rec = Recorder(_search_handler)
    yt = YouTubeClient("KEY", rec.client())
    ids = ["UCnewcreator00000000001"]
    yt.channel_stats(ids, DAY)
    yt.channel_stats(ids, DAY)
    assert len(rec.requests) == 1
    yt.channel_stats(ids, date(2026, 12, 13))
    assert len(rec.requests) == 2


def test_channel_stats_hidden_subscribers() -> None:
    rec = Recorder(_search_handler)
    stats = YouTubeClient("KEY", rec.client()).channel_stats(["UChidden0000000000000002"], DAY)
    hidden = stats["UChidden0000000000000002"]
    assert hidden.subscribers is None and hidden.country is None and hidden.handle is None


def test_channel_stats_chunks_of_fifty() -> None:
    rec = Recorder(lambda _: httpx2.Response(200, json={"items": []}))
    YouTubeClient("KEY", rec.client()).channel_stats([f"UC{i:022d}" for i in range(51)], DAY)
    assert [len(r.url.params["id"].split(",")) for r in rec.requests] == [50, 1]
    assert YouTubeClient("KEY", rec.client()).channel_stats([], DAY) == {}


def test_demo_mode_serves_videos_cached_before_the_paid_placement_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # review S6
    old_request: dict[str, Any] = {
        "endpoint": "videos",
        "params": {"part": "snippet,statistics", "id": "vid00000000"},
    }
    body = _fixture("videos.json")
    cache.cached("youtube", old_request, lambda: body)
    monkeypatch.setenv("DEMO_MODE", "1")
    rec = Recorder()
    got = YouTubeClient("KEY", rec.client()).videos(["vid00000000"])
    assert rec.requests == [] and [p.external_id for p in got] == ["vid00000000"]
    assert got == YouTubeClient("KEY", rec.client()).videos(["vid00000000"])
    with pytest.raises(cache.CacheMissError):
        YouTubeClient("KEY", rec.client()).videos(["never-cached"])
