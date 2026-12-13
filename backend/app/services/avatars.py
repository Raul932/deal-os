"""Creator profile pictures (#207). The picture is the creator's own: their YouTube channel's
avatar, else their TikTok profile's. It is downloaded once to `data/media/avatars/<id>.jpg`, and
`creators.avatar_url` stores `/media/avatars/<id>.jpg`, which the `/media` route serves, so the
picture shows with the network off. A creator with no reachable picture keeps `avatar_url` as
it is and the app shows their initials. Under `DEMO_MODE` nothing is downloaded and a cache
miss means "no picture"."""

import os
import sqlite3
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx2

from app.config import data_dir
from app.services import tiktok_apify
from app.services.cache import CacheMissError, demo_mode
from app.services.media import COVER_TIMEOUT_S, USER_AGENT
from app.services.youtube import YouTubeClient, YouTubeError

AVATAR_SIZE = 240
# YouTube channel avatars are served from these hosts, sized by `=s<pixels>` in the URL.
_YOUTUBE_IMAGE_HOSTS = ("ggpht.com", "googleusercontent.com")
# Picture URLs come from scraped data: only these hosts (and their subdomains) are fetched.
ALLOWED_IMAGE_HOSTS = (
    *_YOUTUBE_IMAGE_HOSTS,
    "ytimg.com",
    "tiktokcdn.com",
    "tiktokcdn-us.com",
    "tiktokv.com",
    "byteoversea.com",
    "ibyteimg.com",
)
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3


def larger(url: str, size: int = AVATAR_SIZE) -> str:
    """A YouTube avatar URL at `size` pixels (`=s88-…` → `=s240-…`); other URLs unchanged."""
    host = urlsplit(url).hostname or ""
    if not host.endswith(_YOUTUBE_IMAGE_HOSTS):
        return url
    head, sep, tail = url.rpartition("=s")
    digits = len(tail) - len(tail.lstrip("0123456789"))
    if not sep or digits == 0:
        return url
    return f"{head}=s{size}{tail[digits:]}"


def avatar_rel_path(creator_id: int) -> str:
    """The picture's path under `data/`."""
    return f"media/avatars/{creator_id}.jpg"


def _stored(creator_id: int) -> str:
    return "/" + avatar_rel_path(creator_id)


def _youtube_url(creator: sqlite3.Row, youtube: YouTubeClient | None) -> str | None:
    channel_id: str | None = creator["youtube_channel_id"]
    if not channel_id or youtube is None:
        return None
    try:
        stats = youtube.channel_stats([channel_id], date.today()).get(channel_id)
    except (CacheMissError, YouTubeError):
        return None
    if stats is not None and stats.avatar_url:
        return larger(stats.avatar_url)
    return None


def _tiktok_url(
    creator: sqlite3.Row,
    tiktok_token: str | None,
    http: httpx2.Client | None,
    refresh: bool,
) -> str | None:
    handle: str | None = creator["tiktok_handle"]
    if not handle:
        return None
    try:
        return tiktok_apify.profile_avatar(handle, tiktok_token, http, refresh=refresh)
    except (CacheMissError, tiktok_apify.ApifyError, ValueError, OSError):
        return None


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == allowed or host.endswith("." + allowed) for allowed in ALLOWED_IMAGE_HOSTS
    )


def _read_image(client: httpx2.Client, url: str) -> bytes | None:
    """GETs `url`, following up to `MAX_REDIRECTS` redirects only to allowed hosts."""
    for _ in range(MAX_REDIRECTS + 1):
        if not _allowed(url):
            return None
        with client.stream(
            "GET", url, headers={"User-Agent": USER_AGENT}, follow_redirects=False
        ) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    return None
                url = str(response.url.join(location))
                continue
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if not response.is_success or content_type not in IMAGE_TYPES:
                return None
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_IMAGE_BYTES:
                    return None
            return bytes(body) or None
    return None


def _download(url: str, http: httpx2.Client | None) -> bytes | None:
    """The image's bytes, or `None` for a URL that is not https on an image host, a redirect
    off those hosts, a failed request, an error status, a body over `MAX_IMAGE_BYTES` or a type
    other than jpeg, png or webp."""
    try:
        if http is None:
            with httpx2.Client(timeout=COVER_TIMEOUT_S) as client:
                return _read_image(client, url)
        return _read_image(http, url)
    except (httpx2.HTTPError, httpx2.InvalidURL):
        return None


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_picture(
    conn: sqlite3.Connection,
    creator_id: int,
    source: str | Path,
    http: httpx2.Client | None = None,
) -> str | None:
    """Stores the picture at `source` (an `http(s)` URL to download, or a local file to copy)
    as the creator's and returns the stored path, or `None` when nothing was stored: the
    download failed or was not an image, the file is missing, or `DEMO_MODE` is on for a URL."""
    text = str(source)
    if isinstance(source, str) and text.startswith(("http://", "https://")):
        if demo_mode():
            return None
        data = _download(text, http)
    else:
        path = Path(source)
        data = path.read_bytes() if path.is_file() else None
    if not data:
        return None
    try:
        _write_atomic(data_dir() / avatar_rel_path(creator_id), data)
    except OSError:
        return None
    stored = _stored(creator_id)
    conn.execute("UPDATE creators SET avatar_url = ? WHERE id = ?", (stored, creator_id))
    conn.commit()
    return stored


def ensure_picture(
    conn: sqlite3.Connection,
    creator: sqlite3.Row,
    youtube: YouTubeClient | None,
    tiktok_token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> str | None:
    """The creator's stored picture path. The file on disk is its own cache: it is not fetched
    again unless `refresh`. Otherwise finds the picture and saves it; `None` when there is none."""
    creator_id: int = creator["id"]
    stored = _stored(creator_id)
    if not refresh and (data_dir() / avatar_rel_path(creator_id)).is_file():
        if creator["avatar_url"] != stored:
            conn.execute("UPDATE creators SET avatar_url = ? WHERE id = ?", (stored, creator_id))
            conn.commit()
        return stored
    url = _youtube_url(creator, youtube)
    if url is not None:
        return save_picture(conn, creator_id, url, http)
    url = _tiktok_url(creator, tiktok_token, http, refresh)
    if url is None:
        return None
    saved = save_picture(conn, creator_id, url, http)
    if saved is None and not refresh and tiktok_token is not None and not demo_mode():
        # TikTok avatar URLs are signed and expire: ask the actor once for a fresh one.
        fresh = _tiktok_url(creator, tiktok_token, http, True)
        if fresh is not None and fresh != url:
            saved = save_picture(conn, creator_id, fresh, http)
    return saved
