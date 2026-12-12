"""Turns a pasted post link into the platform and video it names (the Live URL Analyzer).
Hosts are matched exactly against an allow-list, never by suffix."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.models.schemas import Platform

UNSUPPORTED_MESSAGE = "Paste a YouTube or TikTok video link"

YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
YOUTU_BE_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
TIKTOK_HOSTS = frozenset({"tiktok.com", "www.tiktok.com", "m.tiktok.com"})
TIKTOK_SHORT_HOSTS = frozenset({"vm.tiktok.com", "vt.tiktok.com"})
YOUTUBE_PATH_KINDS = frozenset({"shorts", "live", "embed"})

_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_TIKTOK_ID = re.compile(r"\d+")


class UnsupportedUrlError(ValueError):
    def __init__(self) -> None:
        super().__init__(UNSUPPORTED_MESSAGE)


@dataclass(frozen=True)
class PostUrl:
    """`url` is canonical: `https://www.youtube.com/watch?v=ID` for YouTube, the pasted link
    (stripped, `https://` added when pasted without a scheme) for TikTok. A TikTok short link
    has no `video_id` or `handle` until Apify resolves it."""

    platform: Platform
    url: str
    video_id: str | None
    handle: str | None


def _youtube(video_id: str | None) -> PostUrl:
    if video_id is None or not _YOUTUBE_ID.fullmatch(video_id):
        raise UnsupportedUrlError()
    return PostUrl("youtube", f"https://www.youtube.com/watch?v={video_id}", video_id, None)


def parse_post_url(raw: str) -> PostUrl:
    """Raises `UnsupportedUrlError` for anything that is not one YouTube or TikTok video."""
    text = raw.strip()
    if not text or any(c.isspace() for c in text):
        raise UnsupportedUrlError()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https"):
        raise UnsupportedUrlError()
    host = (parts.hostname or "").lower()
    segments = [s for s in parts.path.split("/") if s]

    if host in YOUTUBE_HOSTS:
        if segments == ["watch"]:
            ids = parse_qs(parts.query).get("v", [])
            return _youtube(ids[0] if ids else None)
        if len(segments) >= 2 and segments[0] in YOUTUBE_PATH_KINDS:
            return _youtube(segments[1])
        raise UnsupportedUrlError()
    if host in YOUTU_BE_HOSTS:
        return _youtube(segments[0] if len(segments) == 1 else None)
    if host in TIKTOK_HOSTS:
        if (
            len(segments) >= 3
            and segments[0].startswith("@")
            and len(segments[0]) > 1
            and segments[1] == "video"
            and _TIKTOK_ID.fullmatch(segments[2])
        ):
            return PostUrl("tiktok", text, segments[2], segments[0][1:].casefold())
        raise UnsupportedUrlError()
    if host in TIKTOK_SHORT_HOSTS:
        if len(segments) != 1:
            raise UnsupportedUrlError()
        return PostUrl("tiktok", text, None, None)
    raise UnsupportedUrlError()
