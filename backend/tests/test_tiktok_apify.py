import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest

from app.services import cache
from app.services.cache import JsonValue
from app.services.tiktok_apify import (
    POST_ACTOR,
    ApifyError,
    fetch_post,
    import_path,
    latest_posts,
    parse_items,
    search_posts,
)

FIXTURE = Path(__file__).parent / "fixtures" / "tiktok" / "profile.json"


def _items() -> list[JsonValue]:
    return cast(list[JsonValue], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _raw() -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


def test_parse_keeps_newest_limit() -> None:
    posts = parse_items(_items(), limit=10)
    assert len(posts) == 10
    dates = [p.posted_at or "" for p in posts]
    assert dates == sorted(dates, reverse=True)
    pinned = {item["id"] for item in _raw() if item["isPinned"]}
    assert pinned.isdisjoint({p.external_id for p in posts})


def test_parse_default_keeps_all_valid_items() -> None:
    assert len(parse_items(_items())) == len(_raw())


def test_parse_maps_fields() -> None:
    raw = _raw()[2]
    post = parse_items(_items())[0]
    assert post.platform == "tiktok"
    assert post.external_id == raw["id"]
    assert post.url == raw["webVideoUrl"]
    assert post.caption == raw["text"]
    assert post.hashtags == ["tag1", "tag2"]
    assert post.views == raw["playCount"]
    assert post.comments_count == raw["commentCount"]
    assert post.posted_at == raw["createTimeISO"]
    assert post.cover_image_url == raw["videoMeta"]["coverUrl"]
    assert post.title is None


def test_is_sponsored() -> None:
    by_id = {p.external_id: p for p in parse_items(_items())}
    raw = _raw()
    assert by_id[raw[5]["id"]].is_sponsored is True
    assert "isSponsored" not in raw[9]
    assert by_id[raw[9]["id"]].is_sponsored is False


def test_missing_play_count() -> None:
    raw = _raw()[8]
    assert "playCount" not in raw
    post = next(p for p in parse_items(_items()) if p.external_id == raw["id"])
    assert post.views is None


def test_unicode_caption() -> None:
    assert parse_items(_items())[0].caption == "Mulțumesc pentru tot ș 🔥 #tag1 #tag2"


def test_skips_malformed() -> None:
    items: list[JsonValue] = ["junk", 3, {"text": "no id"}, *_items()[2:4]]
    assert len(parse_items(items)) == 2


def _failing_client() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("no network call expected")

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_import_file_wins() -> None:
    path = import_path("@Selly")
    assert path.name == "selly.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURE, path)
    assert len(latest_posts("@Selly", token=None, http=_failing_client())) == len(_raw())


def test_actor_call_cached(tmp_path: Path) -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(201, json=_items())

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    assert len(latest_posts("@Selly", token="TOKEN", http=http)) == len(_raw())
    assert len(requests) == 1
    assert requests[0].method == "POST"
    body = json.loads(requests[0].content)
    assert body["profiles"] == ["selly"]
    assert body["resultsPerPage"] == 50  # S7: POSTS_KEPT
    assert len(latest_posts("@Selly", token="TOKEN", http=http)) == len(_raw())
    assert len(requests) == 1
    for path in (tmp_path / "cache").rglob("*.json"):
        assert "TOKEN" not in path.read_text(encoding="utf-8")


def test_no_token_raises() -> None:
    with pytest.raises(ApifyError, match="APIFY_TOKEN is not set"):
        latest_posts("selly", token=None, http=_failing_client())


def test_actor_error_hides_token() -> None:
    http = httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(402)))
    with pytest.raises(ApifyError) as info:
        latest_posts("selly", token="TOKEN", http=http)
    assert "TOKEN" not in str(info.value)
    assert "402" in str(info.value)


@pytest.mark.parametrize("body", [[], {"error": "private"}, [{"error": "x"}]])
def test_empty_or_error_response_not_cached(tmp_path: Path, body: JsonValue) -> None:
    http = httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(201, json=body)))
    with pytest.raises(ApifyError, match="no posts"):
        latest_posts("selly", token="TOKEN", http=http)
    assert not list((tmp_path / "cache").rglob("*.json"))


def test_non_json_body_raises_apify_error() -> None:
    http = httpx2.Client(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, text="<html>"))
    )
    with pytest.raises(ApifyError, match="not JSON"):
        latest_posts("selly", token="TOKEN", http=http)


def test_token_is_sent_in_header_not_url() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(201, json=_items())

    latest_posts(
        "selly", token="TOKEN", http=httpx2.Client(transport=httpx2.MockTransport(handler))
    )
    assert "TOKEN" not in str(requests[0].url)
    assert requests[0].headers["Authorization"] == "Bearer TOKEN"


def test_demo_mode_falls_back_to_the_legacy_cached_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # S1 / S7
    seen: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content)["resultsPerPage"])
        return httpx2.Response(201, json=_items())

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    monkeypatch.setattr("app.services.tiktok_apify.RESULTS_PER_PAGE", 13)
    latest_posts("selly", token="TOKEN", http=http)  # cached before #93: 13 per page
    monkeypatch.undo()
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_MODE", "1")
    assert len(latest_posts("selly", token=None, http=_failing_client())) == len(_raw())
    assert seen == [13]


POST_FIXTURE = Path(__file__).parent / "fixtures" / "apify" / "tiktok_post.json"
POST_URL = "https://www.tiktok.com/@mara.stan/video/7312345678901234567"


def _post_items() -> list[JsonValue]:
    return cast(list[JsonValue], json.loads(POST_FIXTURE.read_text(encoding="utf-8")))


def test_fetch_post_parses_handle_and_flag() -> None:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(201, json=_post_items())

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    found = fetch_post(POST_URL, token="TOKEN", http=http)
    assert found is not None
    assert found.handle == "mara.stan"
    assert found.post.external_id == "7312345678901234567"
    assert found.post.is_sponsored is True
    assert found.post.hashtags == ["ad", "energie"]
    (request,) = requests
    assert POST_ACTOR in request.url.path
    body = json.loads(request.content)
    assert body == {
        "postURLs": [POST_URL],
        "resultsPerPage": 1,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
    }
    assert fetch_post(POST_URL, token="TOKEN", http=http) == found
    assert len(requests) == 1


def test_fetch_post_without_token_raises() -> None:
    with pytest.raises(ApifyError, match="APIFY_TOKEN is not set"):
        fetch_post(POST_URL, token=None, http=_failing_client())


def test_fetch_post_empty_dataset_is_none_and_not_cached() -> None:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(201, json=[])

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    assert fetch_post(POST_URL, token="TOKEN", http=http) is None
    assert fetch_post(POST_URL, token="TOKEN", http=http) is None
    assert len(calls) == 2


def test_fetch_post_token_not_in_cache_key(tmp_path: Path) -> None:
    http = httpx2.Client(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(201, json=_post_items()))
    )
    assert fetch_post(POST_URL, token="SECRET-TOKEN", http=http) is not None
    files = list((tmp_path / "cache").rglob("*.json"))
    assert files
    for path in files:
        assert "SECRET-TOKEN" not in path.read_text(encoding="utf-8")


# --- Future Stars: hashtag and keyword search ---------------------------------------------

SEARCH_DAY = date(2026, 12, 12)


def _seed_item(handle: str, video: str, **author: Any) -> dict[str, Any]:
    return {
        "id": video,
        "webVideoUrl": f"https://www.tiktok.com/@{handle}/video/{video}",
        "text": "ce faceți fraților #romania",
        "createTimeISO": "2026-12-10T10:00:00.000Z",
        "playCount": 120000,
        "commentCount": 300,
        "authorMeta": {"name": handle, **author},
    }


SEARCH_ITEMS: list[dict[str, Any]] = [
    _seed_item(
        "Ana.Pop",
        "7447000000000000001",
        nickName="Ana Pop",
        fans=42000,
        region="ro",
        avatar="https://p16.tiktokcdn.com/ana.jpeg",
    ),
    _seed_item("fara.fani", "7447000000000000002", nickName="Fără Fani"),
    {"id": "7447000000000000003", "webVideoUrl": "https://www.tiktok.com/@x/video/3"},
]


def _search_client(requests: list[httpx2.Request]) -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(201, json=SEARCH_ITEMS)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_search_posts_hashtag_input() -> None:
    requests: list[httpx2.Request] = []
    search_posts("hashtag", "romania", SEARCH_DAY, 30, "TOKEN", _search_client(requests))
    body = json.loads(requests[0].content)
    assert POST_ACTOR in str(requests[0].url)
    assert body["hashtags"] == ["romania"] and "searchQueries" not in body
    assert body["resultsPerPage"] == 30
    assert body["shouldDownloadVideos"] is False


def test_search_posts_query_input() -> None:
    requests: list[httpx2.Request] = []
    search_posts("query", "vlog romania", SEARCH_DAY, 30, "TOKEN", _search_client(requests))
    body = json.loads(requests[0].content)
    assert body["searchQueries"] == ["vlog romania"] and "hashtags" not in body


def test_search_posts_parses_author() -> None:
    posts = search_posts("hashtag", "romania", SEARCH_DAY, 30, "TOKEN", _search_client([]))
    assert len(posts) == 2  # the item without an author is skipped
    ana = posts[0].author
    assert (ana.handle, ana.nickname, ana.fans, ana.region) == ("ana.pop", "Ana Pop", 42000, "RO")
    assert ana.avatar_url == "https://p16.tiktokcdn.com/ana.jpeg"
    assert posts[0].post.views == 120000


def test_author_without_fans() -> None:
    posts = search_posts("hashtag", "romania", SEARCH_DAY, 30, "TOKEN", _search_client([]))
    author = posts[1].author
    assert author.fans is None and author.region is None


def test_search_posts_cached_per_day(tmp_path: Path) -> None:
    requests: list[httpx2.Request] = []
    http = _search_client(requests)
    search_posts("hashtag", "romania", SEARCH_DAY, 30, "TOKEN", http)
    search_posts("hashtag", "romania", SEARCH_DAY, 30, "TOKEN", http)
    assert len(requests) == 1
    search_posts("hashtag", "romania", date(2026, 12, 13), 30, "TOKEN", http)
    assert len(requests) == 2
    for path in (tmp_path / "cache").rglob("*.json"):
        assert "TOKEN" not in path.read_text(encoding="utf-8")


def test_search_no_token_raises() -> None:
    with pytest.raises(ApifyError, match="APIFY_TOKEN is not set"):
        search_posts("hashtag", "romania", SEARCH_DAY, 30, None, _failing_client())
