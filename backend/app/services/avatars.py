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


def find_picture_url(
    creator: sqlite3.Row,
    youtube: YouTubeClient | None,
    tiktok_token: str | None,
    http: httpx2.Client | None = None,
) -> str | None:
    """The creator's picture URL: the YouTube channel's avatar first, then the TikTok profile's.
    A cache miss under `DEMO_MODE` or a client error counts as no picture. Never raises."""
    channel_id: str | None = creator["youtube_channel_id"]
    if channel_id and youtube is not None:
        try:
            stats = youtube.channel_stats([channel_id], date.today()).get(channel_id)
        except (CacheMissError, YouTubeError):
            stats = None
        if stats is not None and stats.avatar_url:
            return larger(stats.avatar_url)
    handle: str | None = creator["tiktok_handle"]
    if handle:
        try:
            return tiktok_apify.profile_avatar(handle, tiktok_token, http)
        except (CacheMissError, tiktok_apify.ApifyError, ValueError, OSError):
            return None
    return None


def _download(url: str, http: httpx2.Client | None) -> bytes | None:
    """The image's bytes, or `None` for a failed request, an error status or a body that is
    not an image."""
    try:
        if http is None:
            with httpx2.Client(timeout=COVER_TIMEOUT_S, follow_redirects=True) as client:
                response = client.get(url, headers={"User-Agent": USER_AGENT})
        else:
            response = http.get(url, headers={"User-Agent": USER_AGENT})
    except (httpx2.HTTPError, httpx2.InvalidURL):
        return None
    content_type = response.headers.get("content-type", "").lower()
    if not response.is_success or not content_type.startswith("image/") or not response.content:
        return None
    return response.content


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
    url = find_picture_url(creator, youtube, tiktok_token, http)
    if url is None:
        return None
    return save_picture(conn, creator_id, url, http)
