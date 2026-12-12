"""YouTube Data API v3 through three endpoints only: `channels`, `playlistItems` and
`videos`. Never `search.list` (100 units a call). Every request is cached to disk; the API
key is added at send time, so it is never part of the cache key, a cache file or an error."""

from typing import Literal

import httpx2

from app.services.cache import JsonValue, cached
from app.services.content import IngestedPost

BASE_URL = "https://www.googleapis.com/youtube/v3"
Endpoint = Literal["channels", "playlistItems", "videos"]


class YouTubeError(RuntimeError):
    """A Data API request failed. The message names the endpoint and status only."""


def as_dict(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def as_list(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def as_str(value: JsonValue) -> str | None:
    return value if isinstance(value, str) and value else None


def as_int(value: JsonValue) -> int | None:
    """Ints, and the digit strings the Data API uses for counts."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


class YouTubeClient:
    def __init__(
        self, api_key: str, http: httpx2.Client | None = None, *, refresh: bool = False
    ) -> None:
        self._key = api_key
        self._http = http or httpx2.Client(timeout=30)
        self._refresh = refresh

    def _get(self, endpoint: Endpoint, params: dict[str, str]) -> dict[str, JsonValue]:
        def fetch() -> JsonValue:
            try:
                response = self._http.get(
                    f"{BASE_URL}/{endpoint}", params={**params, "key": self._key}
                )
            except httpx2.HTTPError as error:
                raise YouTubeError(f"{endpoint} request failed: {type(error).__name__}") from None
            if response.status_code >= 300:
                raise YouTubeError(f"{endpoint} returned {response.status_code}")
            body: JsonValue = response.json()
            return body

        request: dict[str, JsonValue] = {"endpoint": endpoint, "params": dict(params)}
        return as_dict(cached("youtube", request, fetch, refresh=self._refresh))

    def resolve_channel_id(self, handle: str) -> str | None:
        """`@Handle` or `Handle` → channel ID (1 unit), or None if no channel has it."""
        body = self._get("channels", {"part": "id", "forHandle": handle.strip().lstrip("@")})
        items = as_list(body.get("items"))
        return as_str(as_dict(items[0]).get("id")) if items else None

    def latest_videos(self, channel_id: str, limit: int = 10) -> list[IngestedPost]:
        """The channel's `limit` most recent uploads, with title, description and stats."""
        channels = self._get("channels", {"part": "contentDetails", "id": channel_id})
        items = as_list(channels.get("items"))
        if not items:
            return []
        details = as_dict(as_dict(items[0]).get("contentDetails"))
        uploads = as_str(as_dict(details.get("relatedPlaylists")).get("uploads"))
        if uploads is None:
            return []
        playlist = self._get(
            "playlistItems",
            {"part": "contentDetails", "playlistId": uploads, "maxResults": str(limit)},
        )
        ids = [
            vid
            for item in as_list(playlist.get("items"))
            if (vid := as_str(as_dict(as_dict(item).get("contentDetails")).get("videoId")))
        ]
        if not ids:
            return []
        videos = self._get("videos", {"part": "snippet,statistics", "id": ",".join(ids)})
        by_id = {
            vid: as_dict(item)
            for item in as_list(videos.get("items"))
            if (vid := as_str(as_dict(item).get("id")))
        }
        return [_post(vid, by_id[vid]) for vid in ids if vid in by_id]


def _post(video_id: str, item: dict[str, JsonValue]) -> IngestedPost:
    snippet = as_dict(item.get("snippet"))
    stats = as_dict(item.get("statistics"))
    thumbs = as_dict(snippet.get("thumbnails"))
    cover = next(
        (
            url
            for size in ("high", "medium", "default")
            if (url := as_str(as_dict(thumbs.get(size)).get("url")))
        ),
        None,
    )
    return IngestedPost(
        platform="youtube",
        external_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=as_str(snippet.get("title")),
        caption=as_str(snippet.get("description")),
        posted_at=as_str(snippet.get("publishedAt")),
        views=as_int(stats.get("viewCount")),
        comments_count=as_int(stats.get("commentCount")),
        cover_image_url=cover,
        # The Data API exposes no paid-promotion flag.
        is_sponsored=False,
    )
