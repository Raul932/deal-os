import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from PIL import Image

from app.config import data_dir
from app.services import contact_sheet
from app.services.contact_sheet import (
    ContactSheet,
    compose_sheet,
    extract_frame,
    frame_times,
    load_contact_sheet,
    make_contact_sheet,
    probe_duration,
    tile_label,
    tool_path,
)
from app.services.media import MediaToolError

COLOURS = [
    (200, 30, 30),
    (30, 200, 30),
    (30, 30, 200),
    (200, 200, 30),
    (30, 200, 200),
    (200, 30, 200),
    (120, 120, 120),
    (250, 150, 50),
    (50, 150, 250),
]


@pytest.fixture(autouse=True)
def tools_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def which(name: str) -> str:
        return f"/bin/{name}"

    monkeypatch.setattr(contact_sheet.shutil, "which", which)


Done = subprocess.CompletedProcess[bytes]


def done(args: Sequence[str], code: int = 0, out: bytes = b"") -> Done:
    return subprocess.CompletedProcess(list(args), code, stdout=out, stderr=b"boom")


def solid_jpeg(path: Path, colour: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (720, 1280), colour).save(path, "JPEG")


class FakeTools:
    """Answers ffprobe with a duration and writes a solid JPEG for every ffmpeg frame call."""

    def __init__(self, duration: bytes = b"video\naudio\n90\n") -> None:
        self.duration = duration
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(args))
        if "-frames:v" in args:
            n = sum(1 for c in self.calls if "-frames:v" in c) - 1
            solid_jpeg(Path(args[-1]), COLOURS[n % 9])
            return done(args)
        return done(args, out=self.duration)


def test_frame_times_90s() -> None:
    assert frame_times(90) == [5, 15, 25, 35, 45, 55, 65, 75, 85]


def test_frame_times_short_video() -> None:  # Review Focus 5
    t = frame_times(1.0)
    assert len(set(t)) == 9 and all(0 < x < 1.0 for x in t)


def test_tile_label() -> None:
    assert [tile_label(5.0), tile_label(85.9), tile_label(600)] == ["0:05", "1:25", "10:00"]


def test_probe_duration_parses_ffprobe(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(args))
        return done(args, out=b"video\naudio\n90.120000\n")

    assert probe_duration(tmp_path / "v.mp4", run=fake) == pytest.approx(90.12)
    assert calls[0][0] == tool_path("ffprobe")
    assert calls[0][-1] == str(tmp_path / "v.mp4")


@pytest.mark.parametrize(
    ("code", "out"), [(1, b"video\naudio\n90\n"), (0, b"video\nN/A\n"), (0, b"video\n0\n")]
)
def test_probe_duration_bad_output_raises(tmp_path: Path, code: int, out: bytes) -> None:
    with pytest.raises(MediaToolError):
        probe_duration(tmp_path / "v.mp4", run=lambda args: done(args, code, out))


def test_tool_missing_raises_with_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    def which(name: str) -> None:
        return None

    monkeypatch.setattr(contact_sheet.shutil, "which", which)
    with pytest.raises(MediaToolError) as err:
        tool_path("ffmpeg")
    assert "winget" in str(err.value)


def test_extract_frame_args_and_missing_output_raises(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(args))
        return done(args)

    with pytest.raises(MediaToolError):
        extract_frame(tmp_path / "v.mp4", 5.0, tmp_path / "f.jpg", run=fake)
    args = calls[0]
    assert args[0] == tool_path("ffmpeg")
    assert args[args.index("-ss") + 1] == "5.000"
    assert args[args.index("-frames:v") + 1] == "1"
    assert args[-1] == str(tmp_path / "f.jpg")


def test_compose_sheet_grid(tmp_path: Path) -> None:
    frames = [tmp_path / f"f{i}.jpg" for i in range(9)]
    for path, colour in zip(frames, COLOURS, strict=True):
        solid_jpeg(path, colour)
    out = tmp_path / "sheet.png"
    compose_sheet(frames, frame_times(90), out)
    with Image.open(out) as sheet:
        rgb = sheet.convert("RGB")
        assert rgb.size == (1080, 1920)
        centre = rgb.getpixel((360 + 180, 640 + 320))
        assert isinstance(centre, tuple)
        assert all(abs(a - b) < 12 for a, b in zip(centre, COLOURS[4], strict=False))
        assert rgb.getpixel((3, 3)) == (0, 0, 0)


def test_make_contact_sheet_writes_files_and_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    result = make_contact_sheet(tmp_path / "v.mp4", "123", run=FakeTools())
    assert result.sheet == "media/sheets/tiktok-123.png"
    assert result.frames[4] == "media/sheets/tiktok-123/frame_4.jpg"
    assert result.times[0] == 5
    assert (data_dir() / result.sheet).is_file()
    assert all((data_dir() / f).is_file() for f in result.frames)
    assert load_contact_sheet("123") == result


def test_load_contact_sheet_missing_frame_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    result = make_contact_sheet(tmp_path / "v.mp4", "123", run=FakeTools())
    assert isinstance(load_contact_sheet("123"), ContactSheet)
    (data_dir() / result.frames[8]).unlink()
    assert load_contact_sheet("123") is None


def test_make_contact_sheet_failure_leaves_no_sheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    def no_frames(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        return done(args, 1) if "-frames:v" in args else done(args, out=b"video\naudio\n90\n")

    with pytest.raises(MediaToolError):
        make_contact_sheet(tmp_path / "v.mp4", "123", run=no_frames)
    assert load_contact_sheet("123") is None
    assert not (data_dir() / "media/sheets/tiktok-123.png").exists()


def test_probe_duration_audio_only_is_a_slideshow(tmp_path: Path) -> None:
    with pytest.raises(MediaToolError, match="slideshow"):
        probe_duration(tmp_path / "v.mp4", run=lambda args: done(args, out=b"audio\n7.340408\n"))


def test_probe_duration_uses_the_video_stream_not_the_container(tmp_path: Path) -> None:  # S2
    calls: list[list[str]] = []

    def fake(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(args))
        return done(args, out=b"video\n15.000000\n16.500000\n")

    assert probe_duration(tmp_path / "v.mp4", run=fake) == pytest.approx(15.0)
    assert calls[0][calls[0].index("-select_streams") + 1] == "v:0"
    assert frame_times(15.0)[8] < 15.0
    # a stream with no duration (webm, mkv) falls back to the container's
    assert probe_duration(
        tmp_path / "v.mp4", run=lambda args: done(args, out=b"video\nN/A\n12.5\n")
    ) == pytest.approx(12.5)
