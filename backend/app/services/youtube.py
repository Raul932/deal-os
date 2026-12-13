"""YouTube Data API v3 through `channels`, `playlistItems`, `videos` and `commentThreads`, and
the search endpoint (100 units a call) only in `YouTubeClient.search_recent`: Future Stars
discovery, capped by `future_stars.discovery.youtube_max_searches`. Every request is cached to
disk; the API key is added at send time, so it is never part of the cache key, a cache file or
an error."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import httpx2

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

BASE_URL = "https://www.googleapis.com/youtube/v3"
# The most IDs one `videos.list` call takes, and the most items one playlist page returns.
PAGE_MAX = 50
# `videos.list` parts for one post. `paidProductPlacementDetails` carries the creator's
# paid-promotion declaration.
VIDEO_PARTS = "snippet,statistics,paidProductPlacementDetails"
# The parts before #114: a cached answer stored under these still serves the demo.
LEGACY_VIDEO_PARTS = "snippet,statistics"
Endpoint = Literal["channels", "playlistItems", "videos", "commentThreads", "search"]
EMPTY: dict[str, JsonValue] = {"items": []}


class YouTubeError(RuntimeError):
    """A Data API request failed. The message names the endpoint and status only."""


@dataclass(frozen=True)
class Comment:
    """A top-level comment: text and counts only, never who wrote it."""

    id: str  # comment thread id
    video_id: str
    text: str
    like_count: int
    rank: int  # 0-based position in relevance order


@dataclass(frozen=True)
class TrendingVideo:
    """A video on the YouTube trending chart of a region, with its channel."""

    position: int  # 1-based rank in the chart
    video_id: str
    channel_id: str
    channel_title: str
    channel_handle: str | None  # '@x', from the channel's customUrl
    avatar_url: str | None
    title: str = ""  # the video's own title
    description: str = ""  # the video's description

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


@dataclass(frozen=True)
class SearchHit:
    """A recent video the search endpoint found, with its channel."""

    video_id: str
    channel_id: str
    channel_title: str
    title: str
    description: str

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


@dataclass(frozen=True)
class ChannelStats:
    """A channel's name, handle, avatar, subscribers and country."""

    channel_id: str
    title: str
    handle: str | None  # '@x', from the channel's customUrl
    avatar_url: str | None
    subscribers: int | None  # None when hidden or missing, never 0 for unknown
    country: str | None


@dataclass(frozen=True)
class VideoMeta:
    """One video and the channel that posted it."""

    post: IngestedPost
    channel_id: str | None
    channel_title: str | None = None  # the channel's name, from the video's snippet


class YouTubeClient:
    def __init__(
        self, api_key: str, http: httpx2.Client | None = None, *, refresh: bool = False
    ) -> None:
        self._key = api_key
        self._http = http or httpx2.Client(timeout=30)
        self._refresh = refresh

    def _get(
        self,
        endpoint: Endpoint,
        params: dict[str, str],
        *,
        empty_on_missing: bool = False,
        tag: dict[str, JsonValue] | None = None,
        demo_fallback: dict[str, str] | None = None,
    ) -> dict[str, JsonValue]:
        """With `empty_on_missing`, a 404 or a 403 `commentsDisabled` is an empty, cached answer.
        `tag` is added to the cache key only, never sent: it splits answers that change over
        time, such as the trending chart of each day. With `DEMO_MODE`, a miss on `params` falls
        back to the answer cached under `demo_fallback` (the same request with its old parts)."""

        def fetch() -> JsonValue:
            try:
                response = self._http.get(
                    f"{BASE_URL}/{endpoint}",
                    params=params,
                    headers={"X-Goog-Api-Key": self._key},
                )
            except httpx2.HTTPError as error:
                raise YouTubeError(f"{endpoint} request failed: {type(error).__name__}") from None
            if empty_on_missing and _is_missing(response):
                return EMPTY
            if response.status_code >= 300:
                raise YouTubeError(f"{endpoint} returned {response.status_code}")
            try:
                body: JsonValue = response.json()
            except ValueError:
                raise YouTubeError(f"{endpoint} returned a body that is not JSON") from None
            return body

        request: dict[str, JsonValue] = {"endpoint": endpoint, "params": dict(params)}
        if tag:
            request["tag"] = tag
        try:
            return as_dict(cached("youtube", request, fetch, refresh=self._refresh))
        except CacheMissError:
            if demo_fallback is None:
                raise
            old: dict[str, JsonValue] = {"endpoint": endpoint, "params": dict(demo_fallback)}
            return as_dict(cached("youtube", old, fetch))

    def resolve_channel_id(self, handle: str) -> str | None:
        """`@Handle` or `Handle` → channel ID (1 unit), or None if no channel has it."""
        body = self._get("channels", {"part": "id", "forHandle": handle.strip().lstrip("@")})
        items = as_list(body.get("items"))
        return as_str(as_dict(items[0]).get("id")) if items else None

    def latest_videos(self, channel_id: str, limit: int = POSTS_KEPT) -> list[IngestedPost]:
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
            {
                "part": "contentDetails",
                "playlistId": uploads,
                "maxResults": str(min(limit, PAGE_MAX)),
            },
        )
        ids = [
            vid
            for item in as_list(playlist.get("items"))
            if (vid := as_str(as_dict(as_dict(item).get("contentDetails")).get("videoId")))
        ]
        return self.videos(ids)

    def videos(self, ids: Sequence[str]) -> list[IngestedPost]:
        """The videos with these IDs, in the order given, 1 unit per 50 IDs. IDs the API does
        not return (deleted, private) are dropped."""
        by_id: dict[str, dict[str, JsonValue]] = {}
        for start in range(0, len(ids), PAGE_MAX):
            chunk = ids[start : start + PAGE_MAX]
            ids_param = ",".join(chunk)
            body = self._get(
                "videos",
                {"part": VIDEO_PARTS, "id": ids_param},
                demo_fallback={"part": LEGACY_VIDEO_PARTS, "id": ids_param},
            )
            for item in as_list(body.get("items")):
                if vid := as_str(as_dict(item).get("id")):
                    by_id[vid] = as_dict(item)
        return [_post(vid, by_id[vid]) for vid in ids if vid in by_id]

    def trending(self, day: date, region: str = "RO", limit: int = 50) -> list[TrendingVideo]:
        """The `limit` most popular videos in `region` on `day` (1 unit), then their channels'
        handle and avatar (1 unit). Each day is fetched once."""
        tag: dict[str, JsonValue] = {"day": day.isoformat()}
        chart = self._get(
            "videos",
            {
                "part": "snippet",
                "chart": "mostPopular",
                "regionCode": region,
                "maxResults": str(limit),
            },
            tag=tag,
        )
        rows: list[tuple[str, str, str, str, str]] = []
        for item in as_list(chart.get("items")):
            video = as_dict(item)
            snippet = as_dict(video.get("snippet"))
            video_id = as_str(video.get("id"))
            channel_id = as_str(snippet.get("channelId"))
            if video_id and channel_id:
                rows.append(
                    (
                        video_id,
                        channel_id,
                        as_str(snippet.get("channelTitle")) or "",
                        as_str(snippet.get("title")) or "",
                        as_str(snippet.get("description")) or "",
                    )
                )
        channel_ids = list(dict.fromkeys(channel_id for _, channel_id, *_ in rows))
        channels: dict[str, dict[str, JsonValue]] = {}
        if channel_ids:
            body = self._get(
                "channels", {"part": "snippet", "id": ",".join(channel_ids[:50])}, tag=tag
            )
            channels = {
                cid: as_dict(as_dict(item).get("snippet"))
                for item in as_list(body.get("items"))
                if (cid := as_str(as_dict(item).get("id")))
            }
        videos: list[TrendingVideo] = []
        for position, (video_id, channel_id, channel_name, title, description) in enumerate(
            rows, start=1
        ):
            snippet = channels.get(channel_id, {})
            handle = as_str(snippet.get("customUrl"))
            thumbs = as_dict(snippet.get("thumbnails"))
            videos.append(
                TrendingVideo(
                    position=position,
                    video_id=video_id,
                    channel_id=channel_id,
                    channel_title=as_str(snippet.get("title")) or channel_name,
                    channel_handle=f"@{handle.lstrip('@')}" if handle else None,
                    avatar_url=as_str(as_dict(thumbs.get("default")).get("url")),
                    title=title,
                    description=description,
                )
            )
        return videos

    def search_recent(
        self, query: str, day: date, published_days: int, limit: int
    ) -> list[SearchHit]:
        """Videos in Romania, in Romanian, posted in the `published_days` before `day`, most
        viewed first (100 units). Each query is fetched once a day."""
        since = day - timedelta(days=published_days)
        body = self._get(
            "search",
            {
                "part": "snippet",
                "type": "video",
                "q": query,
                "order": "viewCount",
                "regionCode": "RO",
                "relevanceLanguage": "ro",
                "publishedAfter": f"{since.isoformat()}T00:00:00Z",
                "maxResults": str(limit),
            },
            tag={"day": day.isoformat()},
        )
        hits: list[SearchHit] = []
        for item in as_list(body.get("items")):
            entry = as_dict(item)
            snippet = as_dict(entry.get("snippet"))
            video_id = as_str(as_dict(entry.get("id")).get("videoId"))
            channel_id = as_str(snippet.get("channelId"))
            if video_id and channel_id:
                hits.append(
                    SearchHit(
                        video_id=video_id,
                        channel_id=channel_id,
                        channel_title=as_str(snippet.get("channelTitle")) or "",
                        title=as_str(snippet.get("title")) or "",
                        description=as_str(snippet.get("description")) or "",
                    )
                )
        return hits

    def channel_stats(self, ids: Sequence[str], day: date) -> dict[str, ChannelStats]:
        """Snippet and statistics of each channel, 50 a call (1 unit each). Cached per day:
        subscriber counts change."""
        unique = list(dict.fromkeys(ids))
        stats: dict[str, ChannelStats] = {}
        for start in range(0, len(unique), PAGE_MAX):
            chunk = unique[start : start + PAGE_MAX]
            body = self._get(
                "channels",
                {"part": "snippet,statistics", "id": ",".join(chunk)},
                tag={"day": day.isoformat()},
            )
            for item in as_list(body.get("items")):
                entry = as_dict(item)
                channel_id = as_str(entry.get("id"))
                if not channel_id:
                    continue
                snippet = as_dict(entry.get("snippet"))
                statistics = as_dict(entry.get("statistics"))
                handle = as_str(snippet.get("customUrl"))
                hidden = statistics.get("hiddenSubscriberCount") is True
                stats[channel_id] = ChannelStats(
                    channel_id=channel_id,
                    title=as_str(snippet.get("title")) or "",
                    handle=f"@{handle.lstrip('@')}" if handle else None,
                    avatar_url=as_str(
                        as_dict(as_dict(snippet.get("thumbnails")).get("default")).get("url")
                    ),
                    subscribers=None if hidden else as_int(statistics.get("subscriberCount")),
                    country=as_str(snippet.get("country")),
                )
        return stats

    def video(self, video_id: str) -> VideoMeta | None:
        """One video's title, description, stats and channel (1 unit); None when it is missing
        or private."""
        body = self._get(
            "videos",
            {"part": VIDEO_PARTS, "id": video_id},
            demo_fallback={"part": LEGACY_VIDEO_PARTS, "id": video_id},
        )
        items = as_list(body.get("items"))
        if not items:
            return None
        item = as_dict(items[0])
        snippet = as_dict(item.get("snippet"))
        title = as_str(snippet.get("channelTitle"))
        return VideoMeta(
            _post(video_id, item),
            as_str(snippet.get("channelId")),
            title.strip() or None if title else None,
        )

    def top_comments(self, video_id: str, limit: int = 100) -> list[Comment]:
        """The video's `limit` most relevant top-level comments: one page, 1 unit. Empty when
        comments are disabled or the video is gone. Author fields are never read."""
        body = self._get(
            "commentThreads",
            {
                "part": "snippet",
                "videoId": video_id,
                "order": "relevance",
                "maxResults": str(limit),
                "textFormat": "plainText",
            },
            empty_on_missing=True,
        )
        comments: list[Comment] = []
        for item in as_list(body.get("items")):
            thread = as_dict(item)
            top = as_dict(as_dict(thread.get("snippet")).get("topLevelComment"))
            snippet = as_dict(top.get("snippet"))
            thread_id = as_str(thread.get("id"))
            text = as_str(snippet.get("textOriginal"))
            if thread_id is None or not text:
                continue
            comments.append(
                Comment(
                    id=thread_id,
                    video_id=video_id,
                    text=text,
                    like_count=as_int(snippet.get("likeCount")) or 0,
                    rank=len(comments),
                )
            )
        return comments


def _is_missing(response: httpx2.Response) -> bool:
    if response.status_code == 404:
        return True
    if response.status_code != 403:
        return False
    try:
        errors = as_list(as_dict(as_dict(response.json()).get("error")).get("errors"))
    except ValueError:
        return False
    return any(as_str(as_dict(e).get("reason")) == "commentsDisabled" for e in errors)


def _post(video_id: str, item: dict[str, JsonValue]) -> IngestedPost:
    snippet = as_dict(item.get("snippet"))
    stats = as_dict(item.get("statistics"))
    # The creator's paid-promotion declaration. Since 2026-11-16 a missing value means "not
    # declared", so only `true` counts. `youtube_paid` adds the Chrome export as a fallback.
    paid = as_dict(item.get("paidProductPlacementDetails")).get("hasPaidProductPlacement")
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
        likes=as_int(stats.get("likeCount")),
        cover_image_url=cover,
        is_sponsored=paid is True,
    )
