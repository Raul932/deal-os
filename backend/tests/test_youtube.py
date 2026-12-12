import json
from collections.abc import Callable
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
            name = "channels_handle.json" if "forHandle" in params else "channels_uploads.json"
        elif path.endswith("/playlistItems"):
            name = "playlist_items.json"
        elif path.endswith("/videos"):
            name = "videos.json"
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
