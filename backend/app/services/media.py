"""Evidence images under `data/media`. A screenshot from the Claude in Chrome export
(`data/imports/chrome/<platform>/screens/<post id>.png`) shows the paid label and is used
first, for any platform. Otherwise a TikTok cover: its URL is signed and expires within a day,
so the cover is downloaded once, while the URL is fresh, and served from disk after that."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import httpx2

from app.config import data_dir
from app.services.cache import demo_mode
from app.services.import_files import path_under, safe_name

COVER_TIMEOUT_S = 30.0
USER_AGENT = "Mozilla/5.0 (compatible; deal-os/0.1)"
TOOL_TIMEOUT_S = 300
YT_DLP_TIMEOUT_S = 60  # the Live URL Analyzer's limits: its whole run has a time limit
FFMPEG_TIMEOUT_S = 15
MAX_VIDEO_BYTES = 200_000_000
MAX_VIDEO_SECONDS = 600

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[bytes]]
"""Runs an external tool (yt-dlp, ffmpeg, ffprobe). Injected so tests never spawn one."""


class MediaToolError(RuntimeError):
    """An external media tool is missing, failed or gave output we can't use."""


def run_tool(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(list(args), capture_output=True, check=False, timeout=TOOL_TIMEOUT_S)


def run_analyzer_tool(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    """`run_tool` with the shorter timeouts of the Live URL Analyzer (yt-dlp, then ffmpeg and
    ffprobe), so the calls fit inside the run's limit."""
    limit = YT_DLP_TIMEOUT_S if "yt_dlp" in args else FFMPEG_TIMEOUT_S
    return subprocess.run(list(args), capture_output=True, check=False, timeout=limit)


def post_key(platform: str, external_id: str) -> str:
    """The post's stable key, safe as a file name, e.g. `tiktok-123`. Media files are named
    after it, not the row ID, which changes when the DB is rebuilt."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", f"{platform}-{external_id}")


def frame_rel_path(platform: str, external_id: str, suffix: str = ".jpg") -> str:
    """The path under `data/`, as stored in `brand_exposures.evidence_frame_path`."""
    return f"media/frames/{post_key(platform, external_id)}{suffix}"


def screenshot_path(platform: str, external_id: str) -> Path:
    return data_dir() / "imports" / "chrome" / platform / "screens" / f"{external_id}.png"


def copy_screenshot(platform: str, external_id: str) -> str | None:
    """The screenshot's relative path under `media/frames` once copied there, or `None` when
    there is no screenshot. Never raises."""
    if not safe_name(platform):
        return None
    folder = data_dir() / "imports" / "chrome" / platform / "screens"
    source = path_under(folder, external_id, ".png")
    if source is None or not source.is_file():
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
    TikTok the downloaded cover, else `None`. A screenshot copied earlier is kept when the
    export is gone. Never raises."""
    if rel := copy_screenshot(platform, external_id):
        return rel
    kept = frame_rel_path(platform, external_id, ".png")
    if (data_dir() / kept).is_file():  # copied earlier, the import folder is not here now
        return kept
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


def video_rel_path(external_id: str) -> str:
    return f"media/tiktok/{post_key('tiktok', external_id)}.mp4"


def _rejected_marker(path: Path) -> Path:
    return path.with_suffix(".rejected")


def video_rejection(external_id: str) -> str | None:
    """Why the post's video was refused as too large or too long, or `None`."""
    marker = _rejected_marker(data_dir() / video_rel_path(external_id))
    try:
        return marker.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _yt_dlp(*args: str) -> list[str]:
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--use-extractors",
        "TikTok",
        "--no-playlist",
        "--quiet",
        "--no-warnings",
        *args,
    ]


def _too_big(run: Runner, url: str) -> str | None:
    """From yt-dlp's metadata alone, no download: the reason the video is over the size or
    duration limit, or `None` when it is within them or the metadata is unavailable (the
    download's own limits then still apply)."""
    result = run(_yt_dlp("--skip-download", "--dump-single-json", "--", url))
    if result.returncode != 0:
        return None
    try:
        info = json.loads(result.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None
    meta = cast(dict[str, object], info)
    duration = meta.get("duration")
    if isinstance(duration, (int, float)) and duration > MAX_VIDEO_SECONDS:
        return f"video too long: {duration:.0f}s, limit {MAX_VIDEO_SECONDS}s"
    size = meta.get("filesize") or meta.get("filesize_approx")
    if isinstance(size, (int, float)) and size > MAX_VIDEO_BYTES:
        return (
            f"video too large: {size / 1_000_000:.0f} MB, limit {MAX_VIDEO_BYTES // 1_000_000} MB"
        )
    return None


def download_video(external_id: str, url: str, run: Runner = run_tool) -> Path | None:
    """The TikTok MP4 on disk, fetched once with yt-dlp, or `None` (slideshow, deleted post,
    too large or too long, demo mode, network). The file is its own cache, and so is a
    too-large outcome (see `video_rejection`). Size and duration are checked from the metadata
    before the download. Never raises."""
    path = data_dir() / video_rel_path(external_id)
    if path.is_file():
        return path
    if demo_mode() or video_rejection(external_id) is not None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.stem}.part.mp4")
    args = _yt_dlp(
        "--no-progress",
        "--max-filesize",
        str(MAX_VIDEO_BYTES),
        "--match-filter",
        f"duration <= {MAX_VIDEO_SECONDS}",
        "-f",
        "b[ext=mp4]/b",
        "-o",
        str(part),
        "--",
        url,
    )
    try:
        reason = _too_big(run, url)
        if reason is not None:
            _rejected_marker(path).write_text(reason, encoding="utf-8")
            return None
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
