import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import data_dir
from app.main import app
from app.services.media import download_video, video_rel_path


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


Done = subprocess.CompletedProcess[bytes]


class FakeYtDlp:
    def __init__(self, code: int = 0, write: bool = True) -> None:
        self.code = code
        self.write = write
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> Done:
        self.calls.append(list(args))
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
    args = fake.calls[0]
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
