"""Evidence images under `data/media`. A screenshot from the Claude in Chrome export
(`data/imports/chrome/<platform>/screens/<post id>.png`) shows the paid label and is used
first, for any platform. Otherwise a TikTok cover: its URL is signed and expires within a day,
so the cover is downloaded once, while the URL is fresh, and served from disk after that."""

import os
import re
import shutil
import tempfile
from pathlib import Path

import httpx2

from app.config import data_dir
from app.services.cache import demo_mode

COVER_TIMEOUT_S = 30.0
USER_AGENT = "Mozilla/5.0 (compatible; deal-os/0.1)"


def frame_rel_path(platform: str, external_id: str, suffix: str = ".jpg") -> str:
    """The path under `data/`, as stored in `brand_exposures.evidence_frame_path`. It is named
    after the post's stable key, not its row ID, which changes when the DB is rebuilt."""
    key = re.sub(r"[^A-Za-z0-9_-]", "_", f"{platform}-{external_id}")
    return f"media/frames/{key}{suffix}"


def screenshot_path(platform: str, external_id: str) -> Path:
    return data_dir() / "imports" / "chrome" / platform / "screens" / f"{external_id}.png"


def copy_screenshot(platform: str, external_id: str) -> str | None:
    """The screenshot's relative path under `media/frames` once copied there, or `None` when
    there is no screenshot. Never raises."""
    source = screenshot_path(platform, external_id)
    if not source.is_file():
        return None
    rel = frame_rel_path(platform, external_id, ".png")
    target = data_dir() / rel
    try:
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    except OSError:
        return None
    return rel


def evidence_image(
    platform: str, external_id: str, cover_url: str | None, http: httpx2.Client | None = None
) -> str | None:
    """The post's evidence image under `data/`: its screenshot if there is one, else for
    TikTok the downloaded cover, else `None`. Never raises."""
    if rel := copy_screenshot(platform, external_id):
        return rel
    if platform == "tiktok":
        return download_cover(platform, external_id, cover_url, http)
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


def _fetch(url: str, http: httpx2.Client) -> bytes | None:
    response = http.get(url, headers={"User-Agent": USER_AGENT})
    content_type = response.headers.get("content-type", "").lower()
    if not response.is_success or not content_type.startswith("image/"):
        return None
    return response.content


def download_cover(
    platform: str, external_id: str, url: str | None, http: httpx2.Client | None = None
) -> str | None:
    """The cover's relative path once the file is on disk, or `None`. The file is its own
    cache, keyed by the post: it is never fetched twice. Never raises."""
    rel = frame_rel_path(platform, external_id)
    path = data_dir() / rel
    if path.is_file():
        return rel
    if not url or demo_mode():
        return None
    try:
        if http is None:
            with httpx2.Client(timeout=COVER_TIMEOUT_S, follow_redirects=True) as client:
                data = _fetch(url, client)
        else:
            data = _fetch(url, http)
        if not data:
            return None
        _write_atomic(path, data)
    except (httpx2.HTTPError, httpx2.InvalidURL, OSError):
        return None
    return rel
