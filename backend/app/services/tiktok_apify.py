"""TikTok posts through the Apify actor `clockworks~tiktok-profile-scraper`. An export in
`data/imports/apify/tiktok/<handle>.json` (Apify console export, or the Claude-in-Chrome
fallback in the same fields) is read instead of calling Apify. Actor runs are cached to disk;
the token is added at send time, so it is never in the cache key, a cache file or an error."""

import json
from pathlib import Path

import httpx2

from app.config import data_dir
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
APIFY_URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
# The actor's page size is the posts we keep (50), pinned ones included.
RESULTS_PER_PAGE = POSTS_KEPT
# The page size cached before #93: under DEMO_MODE a profile cached with it keeps working.
LEGACY_RESULTS_PER_PAGE = 13
TIMEOUT_S = 300


class ApifyError(RuntimeError):
    """The actor run failed or no token is set. Never contains the token."""


def _clean(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def import_path(handle: str) -> Path:
    return data_dir() / "imports" / "apify" / "tiktok" / f"{_clean(handle)}.json"


def _post(item: dict[str, JsonValue]) -> IngestedPost | None:
    external_id = as_str(item.get("id"))
    url = as_str(item.get("webVideoUrl"))
    if external_id is None or url is None:
        return None
    hashtags = [
        name for tag in as_list(item.get("hashtags")) if (name := as_str(as_dict(tag).get("name")))
    ]
    return IngestedPost(
        platform="tiktok",
        external_id=external_id,
        url=url,
        caption=as_str(item.get("text")),
        hashtags=hashtags,
        posted_at=as_str(item.get("createTimeISO")),
        views=as_int(item.get("playCount")),
        comments_count=as_int(item.get("commentCount")),
        cover_image_url=as_str(as_dict(item.get("videoMeta")).get("coverUrl")),
        is_sponsored=item.get("isSponsored") is True,
    )


def parse_items(items: list[JsonValue], limit: int = POSTS_KEPT) -> list[IngestedPost]:
    """The `limit` newest posts by date: old pinned posts at the top of a profile drop out.
    Items that are not objects, or have no id or URL, are skipped."""
    posts = [p for item in items if isinstance(item, dict) and (p := _post(item))]
    posts.sort(key=lambda p: p.posted_at or "", reverse=True)
    return posts[:limit]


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
        return _run_actor(handle, per_page, token, http, refresh)

    try:
        return run(RESULTS_PER_PAGE)
    except CacheMissError:
        return run(LEGACY_RESULTS_PER_PAGE)


def _run_actor(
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
        if not token:
            raise ApifyError("APIFY_TOKEN is not set")
        client = http or httpx2.Client(timeout=TIMEOUT_S)
        try:
            response = client.post(
                APIFY_URL.format(actor=ACTOR),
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
    return parse_items(fetch_profile(handle, token, http, refresh=refresh))
