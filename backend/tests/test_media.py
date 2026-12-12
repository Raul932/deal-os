from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import data_dir
from app.main import app
from app.services.media import evidence_image, screenshot_path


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
