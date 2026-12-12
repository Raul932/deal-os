"""`POST /api/packshots` and `GET /api/packshots/check`: product images for previews (#140)."""

import io
from pathlib import Path

from fastapi.testclient import TestClient
from httpx2 import Response
from PIL import Image

from app.services.images import MAX_PACKSHOT_BYTES, packshot_path


def image_bytes(fmt: str, size: tuple[int, int] = (2, 2)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=fmt)
    return buffer.getvalue()


def upload(
    client: TestClient, headers: dict[str, str], brand: str, data: bytes, name: str = "p.png"
) -> Response:
    return client.post(
        "/api/packshots",
        data={"brand": brand},
        files={"file": (name, data, "application/octet-stream")},
        headers=headers,
    )


def packshot_files(tmp_path: Path) -> list[Path]:
    folder = tmp_path / "packshots"
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_upload_then_check(client: TestClient, org_headers: dict[str, str]) -> None:
    response = upload(client, org_headers, "Bolt Food", image_bytes("PNG"))
    assert response.status_code == 201
    assert response.json() == {"brand": "Bolt Food", "has_image": True}

    checked = client.get(
        "/api/packshots/check",
        params=[("brand", "Bolt Food"), ("brand", "Tazz")],
        headers=org_headers,
    )
    assert checked.status_code == 200
    assert checked.json() == [
        {"brand": "Bolt Food", "has_image": True},
        {"brand": "Tazz", "has_image": False},
    ]
    path = packshot_path("Bolt Food")
    assert path is not None and path.name == "bolt-food.png"


def test_a_jpeg_is_stored_as_png(client: TestClient, org_headers: dict[str, str]) -> None:
    response = upload(client, org_headers, "Tazz", image_bytes("JPEG", (8, 8)), "tazz.jpg")
    assert response.status_code == 201
    path = packshot_path("Tazz")
    assert path is not None
    with Image.open(path) as stored:
        assert stored.format == "PNG"
        assert stored.size == (8, 8)


def test_a_file_that_is_not_an_image_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    response = upload(client, org_headers, "Tazz", b"brand,category\nTazz,food\n", "x.csv")
    assert response.status_code == 422
    assert response.json()["detail"] == "The file is not an image"
    assert packshot_files(tmp_path) == []


def test_a_file_over_5_mb_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    big = image_bytes("PNG") + b"\0" * (MAX_PACKSHOT_BYTES + 1 - len(image_bytes("PNG")))
    assert len(big) == MAX_PACKSHOT_BYTES + 1
    response = upload(client, org_headers, "Tazz", big)
    assert response.status_code == 413
    assert packshot_files(tmp_path) == []


def test_a_brand_with_no_letter_or_digit_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    response = upload(client, org_headers, "!!!", image_bytes("PNG"))
    assert response.status_code == 422
    assert "letter or a digit" in response.json()["detail"]
    assert packshot_files(tmp_path) == []


def test_a_new_upload_replaces_the_old_image(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    assert upload(client, org_headers, "Pepsi", image_bytes("PNG", (2, 2))).status_code == 201
    assert upload(client, org_headers, "pepsi", image_bytes("PNG", (6, 4))).status_code == 201
    assert [p.name for p in packshot_files(tmp_path)] == ["pepsi.png"]
    with Image.open(tmp_path / "packshots" / "pepsi.png") as stored:
        assert stored.size == (6, 4)


def test_routes_need_an_organization(client: TestClient) -> None:
    assert client.get("/api/packshots/check", params={"brand": "Pepsi"}).status_code == 400
