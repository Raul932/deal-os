from fastapi.testclient import TestClient

from app.config import data_dir
from app.main import app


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
