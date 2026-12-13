import json
import sqlite3
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import httpx2
import pytest

from app.config import data_dir
from app.models.schemas import CreatorCreate, Organization
from app.services import avatars
from app.services.cache import CacheMissError
from app.services.orgs import add_creator
from app.services.tiktok_apify import import_path
from app.services.youtube import ChannelStats, YouTubeClient

YT_AVATAR = "https://yt3.ggpht.com/abc=s88-c-k-c0x00ffffff-no-rj"
TT_AVATAR = "https://p16-sign.tiktokcdn.com/avatar.jpeg"
JPEG = b"\xff\xd8\xff\xe0 a picture"


def _no_network(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError(f"unexpected request: {request.url}")


class FakeYouTube(YouTubeClient):
    """Answers `channel_stats` with one channel whose avatar is `YT_AVATAR`."""

    def __init__(self, avatar: str | None = YT_AVATAR, error: Exception | None = None) -> None:
        super().__init__("KEY", httpx2.Client(transport=httpx2.MockTransport(_no_network)))
        self.avatar = avatar
        self.error = error
        self.calls = 0

    def channel_stats(self, ids: Sequence[str], day: date) -> dict[str, ChannelStats]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return {
            channel_id: ChannelStats(channel_id, "Channel", None, self.avatar, 1000, "RO")
            for channel_id in ids
        }


class Images:
    """A MockTransport handler that serves `body` with `content_type` and records each URL."""

    def __init__(
        self, body: bytes = JPEG, content_type: str = "image/jpeg", status: int = 200
    ) -> None:
        self.body = body
        self.content_type = content_type
        self.status = status
        self.urls: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.urls.append(str(request.url))
        return httpx2.Response(
            self.status, content=self.body, headers={"content-type": self.content_type}
        )

    def client(self) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(self))


@pytest.fixture(autouse=True)
def no_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)


def _creator(conn: sqlite3.Connection, org: Organization, **fields: str) -> sqlite3.Row:
    created, _ = add_creator(conn, org.id, CreatorCreate.model_validate({"name": "Ana", **fields}))
    return conn.execute("SELECT * FROM creators WHERE id = ?", (created.id,)).fetchone()


def _avatar_url(conn: sqlite3.Connection, creator_id: int) -> str | None:
    row = conn.execute("SELECT avatar_url FROM creators WHERE id = ?", (creator_id,)).fetchone()
    return row["avatar_url"]


def _file(creator_id: int) -> Path:
    return data_dir() / avatars.avatar_rel_path(creator_id)


def _tiktok_import(handle: str, avatar: str) -> None:
    path = import_path(handle)
    path.parent.mkdir(parents=True, exist_ok=True)
    items = [{"id": "1", "authorMeta": {"name": handle, "avatar": avatar}}]
    path.write_text(json.dumps(items), encoding="utf-8")


def test_larger_asks_youtube_for_a_bigger_picture() -> None:
    assert avatars.larger(YT_AVATAR) == "https://yt3.ggpht.com/abc=s240-c-k-c0x00ffffff-no-rj"
    assert avatars.larger(TT_AVATAR) == TT_AVATAR


def test_youtube_creator_gets_a_stored_picture(conn: sqlite3.Connection, org: Organization) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    images = Images()
    stored = avatars.ensure_picture(conn, row, FakeYouTube(), None, images.client())
    assert stored == f"/media/avatars/{row['id']}.jpg"
    assert images.urls == ["https://yt3.ggpht.com/abc=s240-c-k-c0x00ffffff-no-rj"]
    assert _file(row["id"]).read_bytes() == JPEG
    assert _avatar_url(conn, row["id"]) == stored


def test_tiktok_only_creator_uses_the_profile_avatar(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _creator(conn, org, tiktok_handle="ana")
    _tiktok_import("ana", TT_AVATAR)
    images = Images()
    stored = avatars.ensure_picture(conn, row, None, None, images.client())
    assert stored == f"/media/avatars/{row['id']}.jpg"
    assert images.urls == [TT_AVATAR]
    assert _avatar_url(conn, row["id"]) == stored


def test_no_handle_means_no_picture(conn: sqlite3.Connection, org: Organization) -> None:
    row = _creator(conn, org, instagram_handle="ana")
    images = Images()
    assert avatars.ensure_picture(conn, row, FakeYouTube(), "TOKEN", images.client()) is None
    assert images.urls == []
    assert _avatar_url(conn, row["id"]) is None


def test_a_404_stores_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    images = Images(status=404)
    assert avatars.ensure_picture(conn, row, FakeYouTube(), None, images.client()) is None
    assert not _file(row["id"]).exists()
    assert _avatar_url(conn, row["id"]) is None


def test_a_body_that_is_not_an_image_stores_nothing(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    images = Images(body=b"<html>login</html>", content_type="text/html")
    assert avatars.ensure_picture(conn, row, FakeYouTube(), None, images.client()) is None
    assert not _file(row["id"]).exists()
    assert _avatar_url(conn, row["id"]) is None


def test_second_call_makes_no_request(conn: sqlite3.Connection, org: Organization) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    avatars.ensure_picture(conn, row, FakeYouTube(), None, Images().client())
    youtube = FakeYouTube()
    images = Images()
    stored = avatars.ensure_picture(conn, row, youtube, None, images.client())
    assert stored == f"/media/avatars/{row['id']}.jpg"
    assert (youtube.calls, images.urls) == (0, [])


def test_refresh_downloads_again(conn: sqlite3.Connection, org: Organization) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    avatars.ensure_picture(conn, row, FakeYouTube(), None, Images().client())
    images = Images(body=b"\xff\xd8\xff\xe0 a newer picture")
    avatars.ensure_picture(conn, row, FakeYouTube(), None, images.client(), refresh=True)
    assert len(images.urls) == 1
    assert _file(row["id"]).read_bytes() == b"\xff\xd8\xff\xe0 a newer picture"


def test_cache_miss_from_youtube_means_no_picture(
    conn: sqlite3.Connection, org: Organization
) -> None:
    row = _creator(conn, org, youtube_channel_id="UCana")
    youtube = FakeYouTube(error=CacheMissError("not cached"))
    images = Images()
    assert avatars.ensure_picture(conn, row, youtube, None, images.client()) is None
    assert images.urls == []


def test_demo_mode_makes_no_network_call(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    row = _creator(conn, org, youtube_channel_id="UCana", tiktok_handle="ana")
    requests: list[str] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        requests.append(str(request.url))
        return httpx2.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    http = httpx2.Client(transport=httpx2.MockTransport(record))
    youtube = YouTubeClient("KEY", http)  # the real client: its cache is empty
    assert avatars.ensure_picture(conn, row, youtube, "TOKEN", http) is None
    # A picture URL known from somewhere is not downloaded either.
    assert avatars.save_picture(conn, row["id"], YT_AVATAR, http) is None
    assert requests == []
    assert _avatar_url(conn, row["id"]) is None


def test_save_picture_copies_a_local_file(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    row = _creator(conn, org, instagram_handle="ana")
    source = tmp_path / "ana.jpg"
    source.write_bytes(JPEG)
    assert avatars.save_picture(conn, row["id"], source) == f"/media/avatars/{row['id']}.jpg"
    assert _file(row["id"]).read_bytes() == JPEG
    assert avatars.save_picture(conn, row["id"], tmp_path / "missing.jpg") is None


def _save(conn: sqlite3.Connection, org: Organization, url: str, client: httpx2.Client) -> None:
    row = _creator(conn, org, instagram_handle="ana")
    assert avatars.save_picture(conn, row["id"], url, client) is None
    assert not _file(row["id"]).exists()


def test_a_host_off_the_list_is_not_fetched(conn: sqlite3.Connection, org: Organization) -> None:
    images = Images()
    _save(conn, org, "https://internal.example.com/a.jpg", images.client())
    assert images.urls == []


def test_http_is_not_fetched(conn: sqlite3.Connection, org: Organization) -> None:
    images = Images()
    _save(conn, org, "http://yt3.ggpht.com/a.jpg", images.client())
    assert images.urls == []


def test_a_redirect_to_a_host_off_the_list_is_not_followed(
    conn: sqlite3.Connection, org: Organization
) -> None:
    urls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        urls.append(str(request.url))
        return httpx2.Response(302, headers={"location": "https://169.254.169.254/latest"})

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    _save(conn, org, "https://yt3.ggpht.com/a.jpg", client)
    assert urls == ["https://yt3.ggpht.com/a.jpg"]


def test_a_redirect_to_an_allowed_host_is_followed(
    conn: sqlite3.Connection, org: Organization
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "yt3.ggpht.com":
            return httpx2.Response(302, headers={"location": "https://lh3.googleusercontent.com/x"})
        return httpx2.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    row = _creator(conn, org, instagram_handle="ana")
    assert avatars.save_picture(conn, row["id"], "https://yt3.ggpht.com/a.jpg", client)


def test_an_oversize_body_is_not_stored(conn: sqlite3.Connection, org: Organization) -> None:
    images = Images(body=b"\xff" * (avatars.MAX_IMAGE_BYTES + 1))
    _save(conn, org, "https://yt3.ggpht.com/a.jpg", images.client())


def test_an_svg_is_not_stored(conn: sqlite3.Connection, org: Organization) -> None:
    images = Images(body=b"<svg/>", content_type="image/svg+xml")
    _save(conn, org, "https://yt3.ggpht.com/a.jpg", images.client())


def test_an_expired_tiktok_url_is_refetched_once(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _creator(conn, org, tiktok_handle="ana")
    old = "https://p16-sign.tiktokcdn.com/old.jpeg"
    new = "https://p16-sign.tiktokcdn.com/new.jpeg"
    asked: list[bool] = []

    def profile_avatar(
        handle: str, token: str | None, http: object = None, *, refresh: bool = False
    ) -> str:
        asked.append(refresh)
        return new if refresh else old

    monkeypatch.setattr(avatars.tiktok_apify, "profile_avatar", profile_avatar)

    def handler(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == old:
            return httpx2.Response(403)
        return httpx2.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    stored = avatars.ensure_picture(conn, row, None, "TOKEN", client)
    assert stored == f"/media/avatars/{row['id']}.jpg"
    assert asked == [False, True]


def test_an_expired_tiktok_url_in_demo_mode_makes_no_call(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    row = _creator(conn, org, tiktok_handle="ana")
    asked: list[bool] = []

    def profile_avatar(
        handle: str, token: str | None, http: object = None, *, refresh: bool = False
    ) -> str:
        asked.append(refresh)
        return "https://p16-sign.tiktokcdn.com/old.jpeg"

    monkeypatch.setattr(avatars.tiktok_apify, "profile_avatar", profile_avatar)
    assert avatars.ensure_picture(conn, row, None, "TOKEN", Images().client()) is None
    assert asked == [False]
