import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import data_dir
from app.main import app
from app.services.media import (
    MAX_VIDEO_BYTES,
    MAX_VIDEO_SECONDS,
    download_video,
    evidence_image,
    screenshot_path,
    video_rejection,
    video_rel_path,
)


def test_serves_cover(client: TestClient) -> None:
    path = data_dir() / "media" / "frames" / "cover-1.jpg"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xd8jpeg")
    r = client.get("/media/frames/cover-1.jpg")
    assert r.status_code == 200
    assert r.content == b"\xff\xd8jpeg"


def test_missing_is_404(client: TestClient) -> None:
    assert client.get("/media/frames/cover-404.jpg").status_code == 404


def test_traversal_is_404(client: TestClient) -> None:  # Review Focus 5
    (data_dir() / "deal_os.db").write_bytes(b"secret")
    (data_dir() / "media").mkdir()
    for url in (
        "/media/../deal_os.db",
        "/media/%2e%2e/deal_os.db",
        "/media/%2e%2e%2fdeal_os.db",
        "/media/..%5cdeal_os.db",
    ):
        r = client.get(url)
        assert r.status_code == 404, url
        assert b"secret" not in r.content


def test_media_not_in_schema() -> None:
    assert not [p for p in app.openapi()["paths"] if p.startswith("/media")]


PNG = b"\x89PNG\r\n\x1a\nfake-png"


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    return tmp_path


def _screenshot(platform: str, external_id: str) -> Path:
    path = screenshot_path(platform, external_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG)
    return path


def _refusing_client() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"no download expected: {request.url}")

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_screenshot_path(data: Path) -> None:
    expected = data / "imports" / "chrome" / "instagram" / "screens" / "DdAbc.png"
    assert screenshot_path("instagram", "DdAbc") == expected


def test_screenshot_copied_as_evidence(data: Path) -> None:
    _screenshot("instagram", "DdAbc-1")
    rel = evidence_image("instagram", "DdAbc-1", None)
    assert rel == "media/frames/instagram-DdAbc-1.png"
    assert (data / rel).read_bytes() == PNG


def test_screenshot_wins_over_cover(data: Path) -> None:  # Review Focus 4
    _screenshot("tiktok", "7400")
    rel = evidence_image("tiktok", "7400", "https://expired.example/c.jpg", _refusing_client())
    assert rel == "media/frames/tiktok-7400.png"


def test_tiktok_without_screenshot_downloads_cover(data: Path) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"})

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    assert evidence_image("tiktok", "7401", "https://cdn/c.jpg", http) == (
        "media/frames/tiktok-7401.jpg"
    )


def test_no_screenshot_youtube_none(data: Path) -> None:
    assert evidence_image("youtube", "abc", "https://i.ytimg.com/x.jpg", _refusing_client()) is None
    assert evidence_image("instagram", "DdNone", None, _refusing_client()) is None


Done = subprocess.CompletedProcess[bytes]


class FakeYtDlp:
    def __init__(self, code: int = 0, write: bool = True, info: str = "") -> None:
        self.code = code
        self.write = write
        self.info = info
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> Done:
        self.calls.append(list(args))
        if "--dump-single-json" in args:  # the metadata call: no download
            return subprocess.CompletedProcess(list(args), 0, self.info.encode(), b"")
        if self.write:
            Path(args[args.index("-o") + 1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(list(args), self.code, b"", b"ERROR: gone")


def test_download_video_runs_yt_dlp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakeYtDlp()
    path = download_video("123", "https://www.tiktok.com/@a/video/123", run=fake)
    assert path is not None and path.is_file()
    assert path == data_dir() / video_rel_path("123")
    assert video_rel_path("123") == "media/tiktok/tiktok-123.mp4"
    args = fake.calls[-1]
    assert args[:3] == [sys.executable, "-m", "yt_dlp"]
    assert "--no-playlist" in args
    assert args[args.index("-f") + 1] == "b[ext=mp4]/b"
    assert "-o" in args
    assert args[-1] == "https://www.tiktok.com/@a/video/123"
    assert [p.name for p in path.parent.iterdir()] == ["tiktok-123.mp4"]


def test_download_video_existing_file_makes_no_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    existing = data_dir() / video_rel_path("123")
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"mp4")
    fake = FakeYtDlp()
    assert download_video("123", "https://x", run=fake) == existing
    assert fake.calls == []


def test_download_video_failure_returns_none_and_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert download_video("123", "https://x", run=FakeYtDlp(code=1)) is None
    folder = data_dir() / "media" / "tiktok"
    assert not folder.exists() or list(folder.iterdir()) == []


def test_download_video_timeout_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    def slow(args: Sequence[str]) -> Done:
        raise subprocess.TimeoutExpired(list(args), 300)

    assert download_video("123", "https://x", run=slow) is None


def test_download_video_demo_mode_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_MODE", "1")
    fake = FakeYtDlp()
    assert download_video("123", "https://x", run=fake) is None
    assert fake.calls == []


def test_download_video_checks_metadata_first_and_limits_the_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # S3
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakeYtDlp(info='{"duration": 30, "filesize_approx": 5000000}')
    assert download_video("123", "https://x", run=fake) is not None
    meta, download = fake.calls
    assert "--skip-download" in meta and "--dump-single-json" in meta
    assert download[download.index("--max-filesize") + 1] == str(MAX_VIDEO_BYTES)
    assert download[download.index("--match-filter") + 1] == f"duration <= {MAX_VIDEO_SECONDS}"


@pytest.mark.parametrize(
    ("info", "reason"),
    [
        ('{"duration": 4000, "filesize": 1000}', "too long"),
        ('{"duration": 30, "filesize_approx": 900000000}', "too large"),
    ],
)
def test_download_video_over_limit_is_not_downloaded_and_is_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, info: str, reason: str
) -> None:  # S3
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakeYtDlp(info=info)
    assert download_video("123", "https://x", run=fake) is None
    assert len(fake.calls) == 1 and "--dump-single-json" in fake.calls[0]
    assert reason in (video_rejection("123") or "")
    again = FakeYtDlp(info=info)
    assert download_video("123", "https://x", run=again) is None
    assert again.calls == []


def test_screenshot_id_with_path_parts_is_never_read(data: Path) -> None:  # S5
    secret = data / "secret.png"
    secret.write_bytes(PNG)
    folder = data / "imports" / "chrome" / "instagram" / "screens"
    folder.mkdir(parents=True)
    for bad in ("../../../../secret", "..", "a/b", "a\\b"):
        assert evidence_image("instagram", bad, None, _refusing_client()) is None
    assert not (data / "media").exists()
    assert evidence_image("../instagram", "x", None, _refusing_client()) is None


def test_screenshot_copied_earlier_survives_without_the_import_folder(data: Path) -> None:  # S3
    _screenshot("tiktok", "7402")
    rel = evidence_image("tiktok", "7402", "https://cdn/c.jpg", _refusing_client())
    assert rel == "media/frames/tiktok-7402.png"
    screenshot_path("tiktok", "7402").unlink()
    again = evidence_image("tiktok", "7402", "https://cdn/c.jpg", _refusing_client())
    assert again == rel


def test_download_video_restricts_extractors_and_ends_options_before_the_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakeYtDlp(info='{"duration": 30}')
    assert download_video("123", "https://www.tiktok.com/@a/video/123", run=fake) is not None
    for args in fake.calls:
        assert args[args.index("--use-extractors") + 1] == "TikTok"
        assert args[-2] == "--"
