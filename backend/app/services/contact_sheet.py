"""Contact sheets: 9 frames of a video in a 3x3 grid, each tile with its timestamp burned into
the top-left corner. The 9 single frames are kept as evidence, and a sidecar JSON records the
duration and the frame times, so a finished sheet never needs the MP4 again."""

import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from app.config import data_dir
from app.services.media import MediaToolError, Runner, post_key, run_tool

TILES = 9
COLUMNS = 3
TILE_WIDTH = 360
LABEL_FONT_SIZE = 28
LABEL_PAD = 6
PLATFORM = "tiktok"


def frame_times(duration: float, n: int = TILES) -> list[float]:
    """Frame `i` sits at `(i + 0.5) / n` of the video: the middle of each equal slice."""
    return [(i + 0.5) * duration / n for i in range(n)]


def tile_label(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def tool_path(name: Literal["ffmpeg", "ffprobe"]) -> str:
    found = shutil.which(name)
    if not found:
        raise MediaToolError(f"{name} not found on PATH: winget install Gyan.FFmpeg")
    return found


def probe_duration(video: Path, run: Runner = run_tool) -> float:
    """The video stream's duration in seconds (not the container's: audio can outlast the
    video, and a frame asked for past the last video frame is never written). Falls back to
    the container's when the stream has none. A file with no video stream (a TikTok photo
    slideshow comes down as its soundtrack) raises `MediaToolError`."""
    args = [
        tool_path("ffprobe"),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_type,duration:format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video),
    ]
    result = run(args)
    if result.returncode != 0:
        raise MediaToolError(f"ffprobe failed on {video.name}: {_stderr(result.stderr)}")
    lines = result.stdout.decode("utf-8", "replace").split()
    if "video" not in lines:
        raise MediaToolError("no video stream: a photo slideshow")
    after = lines[lines.index("video") + 1 :]
    duration: float | None = None
    for text in (after[0] if after else "", lines[-1]):
        try:
            duration = float(text)
            break
        except ValueError:
            continue
    if duration is None:
        raise MediaToolError(f"ffprobe gave no duration for {video.name}: {lines[-1]!r}")
    if duration <= 0:
        raise MediaToolError(f"ffprobe gave duration {duration} for {video.name}")
    return duration


def extract_frame(video: Path, at: float, out: Path, run: Runner = run_tool) -> None:
    args = [
        tool_path("ffmpeg"),
        "-y",
        "-v",
        "error",
        "-ss",
        f"{at:.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(out),
    ]
    result = run(args)
    if result.returncode != 0 or not out.is_file():
        raise MediaToolError(f"ffmpeg gave no frame at {at:.3f}s: {_stderr(result.stderr)}")


def _stderr(raw: bytes) -> str:
    return raw.decode("utf-8", "replace").strip()[-300:]


def compose_sheet(frames: Sequence[Path], times: Sequence[float], out: Path) -> None:
    """Tile 0 top-left, row by row. Tiles are `TILE_WIDTH` wide and keep the first frame's
    aspect ratio."""
    font = ImageFont.load_default(size=LABEL_FONT_SIZE)
    tiles: list[Image.Image] = []
    for path in frames:
        with Image.open(path) as img:
            tiles.append(img.convert("RGB"))
    first = tiles[0]
    tile_height = round(TILE_WIDTH * first.height / first.width)
    rows = -(-len(tiles) // COLUMNS)
    sheet = Image.new("RGB", (TILE_WIDTH * COLUMNS, tile_height * rows), (0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    for i, (tile, at) in enumerate(zip(tiles, times, strict=True)):
        x, y = (i % COLUMNS) * TILE_WIDTH, (i // COLUMNS) * tile_height
        sheet.paste(tile.resize((TILE_WIDTH, tile_height)), (x, y))
        label = tile_label(at)
        left, top, right, bottom = draw.textbbox((0, 0), label, font=font)
        box = (x, y, x + right - left + 2 * LABEL_PAD, y + bottom - top + 2 * LABEL_PAD)
        draw.rectangle(box, fill=(0, 0, 0))
        draw.text((x + LABEL_PAD - left, y + LABEL_PAD - top), label, font=font, fill="white")
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "PNG")


def _key(external_id: str) -> str:
    return post_key(PLATFORM, external_id)


def sheet_rel_path(external_id: str) -> str:
    return f"media/sheets/{_key(external_id)}.png"


def _frames_dir_rel(external_id: str) -> str:
    return f"media/sheets/{_key(external_id)}"


def frame_rel_paths(external_id: str) -> list[str]:
    base = _frames_dir_rel(external_id)
    return [f"{base}/frame_{i}.jpg" for i in range(TILES)]


def _sidecar(external_id: str) -> Path:
    return data_dir() / _frames_dir_rel(external_id) / "sheet.json"


@dataclass(frozen=True)
class ContactSheet:
    sheet: str
    frames: list[str]
    times: list[float]


def load_contact_sheet(external_id: str) -> ContactSheet | None:
    """The finished sheet: its sidecar and all 10 files are on disk. Anything less is None."""
    sidecar = _sidecar(external_id)
    sheet = sheet_rel_path(external_id)
    frames = frame_rel_paths(external_id)
    root = data_dir()
    if not sidecar.is_file() or not all((root / p).is_file() for p in [sheet, *frames]):
        return None
    try:
        raw = json.loads(sidecar.read_text(encoding="utf-8"))
        times = [float(t) for t in raw["times"]]
    except (ValueError, KeyError, TypeError):
        return None
    if len(times) != TILES:
        return None
    return ContactSheet(sheet=sheet, frames=frames, times=times)


def make_contact_sheet(video: Path, external_id: str, run: Runner = run_tool) -> ContactSheet:
    """Extracts 9 frames, composes the sheet and writes the sidecar last. Frames go to a temp
    dir first and are moved into place, so a half-made sheet never counts as existing."""
    duration = probe_duration(video, run)
    times = frame_times(duration)
    root = data_dir()
    frames_dir = root / _frames_dir_rel(external_id)
    frames_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=frames_dir.parent) as tmp:
        tmp_frames = [Path(tmp) / f"frame_{i}.jpg" for i in range(TILES)]
        for at, out in zip(times, tmp_frames, strict=True):
            extract_frame(video, at, out, run)
        tmp_sheet = Path(tmp) / "sheet.png"
        compose_sheet(tmp_frames, times, tmp_sheet)
        _sidecar(external_id).unlink(missing_ok=True)
        frames_dir.mkdir(parents=True, exist_ok=True)
        for src, rel in zip(tmp_frames, frame_rel_paths(external_id), strict=True):
            os.replace(src, root / rel)
        os.replace(tmp_sheet, root / sheet_rel_path(external_id))
    sidecar = {"duration": duration, "times": times}
    _sidecar(external_id).write_text(json.dumps(sidecar), encoding="utf-8")
    return ContactSheet(
        sheet=sheet_rel_path(external_id), frames=frame_rel_paths(external_id), times=times
    )
