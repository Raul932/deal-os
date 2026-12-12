"""Evidence images under `data/media`. A TikTok cover URL is signed and expires within a day,
so the cover is downloaded once, while the URL is fresh, and served from disk after that."""

import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx2

from app.config import data_dir
from app.services.cache import demo_mode

COVER_TIMEOUT_S = 30.0
USER_AGENT = "Mozilla/5.0 (compatible; deal-os/0.1)"
TOOL_TIMEOUT_S = 300

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[bytes]]
"""Runs an external tool (yt-dlp, ffmpeg, ffprobe). Injected so tests never spawn one."""


class MediaToolError(RuntimeError):
    """An external media tool is missing, failed or gave output we can't use."""


def run_tool(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(list(args), capture_output=True, check=False, timeout=TOOL_TIMEOUT_S)


def post_key(platform: str, external_id: str) -> str:
    """The post's stable key, safe as a file name, e.g. `tiktok-123`. Media files are named
    after it, not the row ID, which changes when the DB is rebuilt."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", f"{platform}-{external_id}")


def frame_rel_path(platform: str, external_id: str) -> str:
    """The path under `data/`, as stored in `brand_exposures.evidence_frame_path`."""
    return f"media/frames/{post_key(platform, external_id)}.jpg"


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


def video_rel_path(external_id: str) -> str:
    return f"media/tiktok/{post_key('tiktok', external_id)}.mp4"


def download_video(external_id: str, url: str, run: Runner = run_tool) -> Path | None:
    """The TikTok MP4 on disk, fetched once with yt-dlp, or `None` (slideshow, deleted post,
    demo mode, network). The file is its own cache. Never raises."""
    path = data_dir() / video_rel_path(external_id)
    if path.is_file():
        return path
    if demo_mode():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.stem}.part.mp4")
    args = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-progress",
        "--quiet",
        "--no-warnings",
        "-f",
        "b[ext=mp4]/b",
        "-o",
        str(part),
        url,
    ]
    try:
        result = run(args)
        if result.returncode != 0 or not part.is_file() or part.stat().st_size == 0:
            return None
        os.replace(part, path)
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        part.unlink(missing_ok=True)
        part.with_name(f"{part.name}.part").unlink(missing_ok=True)
    return path
