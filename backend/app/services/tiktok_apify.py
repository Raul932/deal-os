"""TikTok posts through Apify: a profile's latest posts with `clockworks~tiktok-profile-scraper`,
one post by URL with `clockworks~tiktok-scraper` (the Live URL Analyzer), and the posts of one
hashtag or search query with the same actor (Future Stars discovery). An export in
`data/imports/apify/tiktok/<handle>.json` (Apify console export, or the Claude-in-Chrome
fallback in the same fields) is read instead of calling Apify. Actor runs are cached to disk;
the token is added at send time, so it is never in the cache key, a cache file or an error."""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import httpx2

from app.config import data_dir
from app.services.ad_decision import ad_fields, post_brand
from app.services.cache import (
    CacheMissError,
    JsonValue,
    as_dict,
    as_int,
    as_list,
    as_str,
    cached,
)
from app.services.content import POSTS_KEPT, IngestedPost

ACTOR = "clockworks~tiktok-profile-scraper"
POST_ACTOR = "clockworks~tiktok-scraper"
APIFY_URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
# The actor's page size is the posts we keep (50), pinned ones included.
RESULTS_PER_PAGE = POSTS_KEPT
# The page size cached before #93: under DEMO_MODE a profile cached with it keeps working.
LEGACY_RESULTS_PER_PAGE = 13
TIMEOUT_S = 300
ANALYZER_TIMEOUT_S = 100  # the Live URL Analyzer waits less: its whole run has a limit


class ApifyError(RuntimeError):
    """The actor run failed or no token is set. Never contains the token."""


def _clean(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def import_path(handle: str) -> Path:
    return data_dir() / "imports" / "apify" / "tiktok" / f"{_clean(handle)}.json"


def _post(item: dict[str, JsonValue], owner: str | None = None) -> IngestedPost | None:
    external_id = as_str(item.get("id"))
    url = as_str(item.get("webVideoUrl"))
    if external_id is None or url is None:
        return None
    hashtags = [
        name for tag in as_list(item.get("hashtags")) if (name := as_str(as_dict(tag).get("name")))
    ]
    decision, reason = ad_fields(item)
    return IngestedPost(
        platform="tiktok",
        external_id=external_id,
        url=url,
        caption=as_str(item.get("text")),
        hashtags=hashtags,
        posted_at=as_str(item.get("createTimeISO")),
        views=as_int(item.get("playCount")),
        comments_count=as_int(item.get("commentCount")),
        likes=as_int(item.get("diggCount")),
        cover_image_url=as_str(as_dict(item.get("videoMeta")).get("coverUrl")),
        is_sponsored=item.get("isSponsored") is True,
        ad_decision=decision,
        ad_reason=reason,
        ad_brand=post_brand(item, owner),
    )


def parse_items(
    items: list[JsonValue], limit: int = POSTS_KEPT, owner: str | None = None
) -> list[IngestedPost]:
    """The `limit` newest posts by date: old pinned posts at the top of a profile drop out.
    Items that are not objects, or have no id or URL, are skipped."""
    posts = [p for item in items if isinstance(item, dict) and (p := _post(item, owner))]
    posts.sort(key=lambda p: p.posted_at or "", reverse=True)
    return posts[:limit]


def _run_actor(
    actor: str, run_input: dict[str, JsonValue], token: str | None, http: httpx2.Client | None
) -> JsonValue:
    if not token:
        raise ApifyError("APIFY_TOKEN is not set")
    client = http or httpx2.Client(timeout=TIMEOUT_S)
    try:
        response = client.post(
            APIFY_URL.format(actor=actor),
            headers={"Authorization": f"Bearer {token}"},
            json=run_input,
        )
    except httpx2.HTTPError as error:
        raise ApifyError(f"actor request failed: {type(error).__name__}") from None
    if response.status_code >= 300:
        raise ApifyError(f"actor returned {response.status_code}")
    try:
        body: JsonValue = response.json()
    except ValueError:
        raise ApifyError("actor returned a body that is not JSON") from None
    return body


def fetch_profile(
    handle: str,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> list[JsonValue]:
    """The raw dataset items for one profile: the import file if present, else the actor."""
    path = import_path(handle)
    if path.is_file():
        return as_list(json.loads(path.read_text(encoding="utf-8")))

    def run(per_page: int) -> list[JsonValue]:
        return _profile_items(handle, per_page, token, http, refresh)

    try:
        return run(RESULTS_PER_PAGE)
    except CacheMissError:
        return run(LEGACY_RESULTS_PER_PAGE)


def _profile_items(
    handle: str, per_page: int, token: str | None, http: httpx2.Client | None, refresh: bool
) -> list[JsonValue]:
    run_input: dict[str, JsonValue] = {
        "profiles": [_clean(handle)],
        "resultsPerPage": per_page,
        "profileSorting": "latest",
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
    }

    def fetch() -> JsonValue:
        body = _run_actor(ACTOR, run_input, token, http)
        items = as_list(body)
        if not any(isinstance(i, dict) and i.get("id") for i in items):
            raise ApifyError("actor returned no posts")
        return body

    request: dict[str, JsonValue] = {"actor": ACTOR, "input": run_input}
    return as_list(cached("apify_tiktok", request, fetch, refresh=refresh))


def latest_posts(
    handle: str,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> list[IngestedPost]:
    owner = handle.strip().lstrip("@").lower()
    return parse_items(fetch_profile(handle, token, http, refresh=refresh), owner=owner)


@dataclass(frozen=True)
class TikTokPost:
    """One post and its author's handle (lower case, no `@`)."""

    post: IngestedPost
    handle: str | None


class _NoPost(Exception):
    """The actor found no post: not cached, so a post that comes back public is seen."""


def fetch_post(
    url: str,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> TikTokPost | None:
    """One TikTok post by URL (short links included). None when the actor returns no post
    (deleted, private, or not a video). Raises `ApifyError` without a token or on failure."""
    run_input: dict[str, JsonValue] = {
        "postURLs": [url],
        "resultsPerPage": 1,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
    }

    def fetch() -> JsonValue:
        body = _run_actor(POST_ACTOR, run_input, token, http)
        if not any(isinstance(i, dict) and _post(i) for i in as_list(body)):
            raise _NoPost
        return body

    request: dict[str, JsonValue] = {"actor": POST_ACTOR, "input": run_input}
    try:
        items = as_list(cached("apify_tiktok", request, fetch, refresh=refresh))
    except _NoPost:
        return None
    for item in items:
        if isinstance(item, dict) and (post := _post(item)):
            name = as_str(as_dict(item.get("authorMeta")).get("name"))
            return TikTokPost(post, _clean(name) if name else None)
    return None


@dataclass(frozen=True)
class TikTokAuthor:
    """The author of a post, as the actor's `authorMeta` gives it."""

    handle: str  # lower case, no `@`
    nickname: str | None
    fans: int | None  # None when the actor leaves it out, never 0 for unknown
    region: str | None  # upper case, e.g. "RO"
    avatar_url: str | None


@dataclass(frozen=True)
class TikTokSeedPost:
    post: IngestedPost
    author: TikTokAuthor


def _author(item: dict[str, JsonValue]) -> TikTokAuthor | None:
    meta = as_dict(item.get("authorMeta"))
    name = as_str(meta.get("name"))
    if not name or not _clean(name):
        return None
    region = as_str(meta.get("region"))
    return TikTokAuthor(
        handle=_clean(name),
        nickname=as_str(meta.get("nickName")),
        fans=as_int(meta.get("fans")),
        region=region.strip().upper() or None if region else None,
        avatar_url=as_str(meta.get("avatar")),
    )


def profile_avatar(
    handle: str,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> str | None:
    """The profile picture URL (`authorMeta.avatar`) of the first post that has one, from the
    profile's import file or its actor run (cached by ingest), or `None`. Raises what
    `fetch_profile` raises."""
    for item in fetch_profile(handle, token, http, refresh=refresh):
        if isinstance(item, dict) and (author := _author(item)) and author.avatar_url:
            return author.avatar_url
    return None


def search_posts(
    kind: Literal["hashtag", "query"],
    seed: str,
    day: date,
    per_seed: int,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> list[TikTokSeedPost]:
    """The posts of one hashtag (no `#`) or search query, with their authors. One actor run,
    cached per seed and day (results change daily). Items without a post or an author are
    skipped. Raises `ApifyError` without a token, on failure or when no post comes back (that
    answer is not cached)."""
    run_input: dict[str, JsonValue] = {
        "hashtags" if kind == "hashtag" else "searchQueries": [seed],
        "resultsPerPage": per_seed,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
    }

    def fetch() -> JsonValue:
        body = _run_actor(POST_ACTOR, run_input, token, http)
        # An empty or error answer is not cached: the seed is noted and can be retried.
        if not any(isinstance(i, dict) and _post(i) and _author(i) for i in as_list(body)):
            raise ApifyError("actor returned no posts")
        return body

    request: dict[str, JsonValue] = {
        "actor": POST_ACTOR,
        "input": run_input,
        "day": day.isoformat(),
    }
    found: list[TikTokSeedPost] = []
    for item in as_list(cached("apify_tiktok", request, fetch, refresh=refresh)):
        if not isinstance(item, dict):
            continue
        post = _post(item)
        author = _author(item)
        if post and author:
            found.append(TikTokSeedPost(post, author))
    return found
