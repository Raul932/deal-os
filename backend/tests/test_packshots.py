"""`POST /api/packshots` and `GET /api/packshots/check`: product images for previews (#140)."""

import io
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient
from httpx2 import Response
from PIL import Image

from app.models.schemas import Organization
from app.services.images import MAX_PACKSHOT_BYTES, packshot_path
from app.services.orgs import create_org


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
    """Every file stored under data/packshots, in any folder."""
    folder = tmp_path / "packshots"
    return sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []


def test_upload_then_check(
    client: TestClient, org_headers: dict[str, str], org: Organization
) -> None:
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
    path = packshot_path(org.id, "Bolt Food")
    assert path is not None and path.name == "bolt-food.png"
    assert path.parent.name == str(org.id)


def test_a_jpeg_is_stored_as_png(
    client: TestClient, org_headers: dict[str, str], org: Organization
) -> None:
    response = upload(client, org_headers, "Tazz", image_bytes("JPEG", (8, 8)), "tazz.jpg")
    assert response.status_code == 201
    path = packshot_path(org.id, "Tazz")
    assert path is not None
    with Image.open(path) as stored:
        assert stored.format == "PNG"
        assert stored.size == (8, 8)


def test_a_file_that_is_not_an_image_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    response = upload(client, org_headers, "Tazz", b"brand,category\nTazz,food\n", "x.csv")
    assert response.status_code == 422
    assert response.json()["detail"] == "The file is not a PNG or JPEG image"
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
    client: TestClient, org_headers: dict[str, str], org: Organization, tmp_path: Path
) -> None:
    assert upload(client, org_headers, "Pepsi", image_bytes("PNG", (2, 2))).status_code == 201
    assert upload(client, org_headers, "pepsi", image_bytes("PNG", (6, 4))).status_code == 201
    assert [p.name for p in packshot_files(tmp_path)] == ["pepsi.png"]
    with Image.open(tmp_path / "packshots" / str(org.id) / "pepsi.png") as stored:
        assert stored.size == (6, 4)


def test_routes_need_an_organization(client: TestClient) -> None:
    assert client.get("/api/packshots/check", params={"brand": "Pepsi"}).status_code == 400


def heavy_png(width: int, height: int) -> bytes:
    """A flat-colour 1-bit PNG: tiny to send, large once decoded."""
    buffer = io.BytesIO()
    Image.new("1", (width, height)).save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def test_another_organization_cannot_change_an_image(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    org: Organization,
    tmp_path: Path,
) -> None:
    other = create_org(conn, "Other Org")
    other_headers = {"X-Org-Id": str(other.id)}
    assert upload(client, org_headers, "Coca-Cola", image_bytes("PNG", (2, 2))).status_code == 201
    mine = packshot_path(org.id, "Coca-Cola")
    assert mine is not None
    before = mine.read_bytes()

    def has_image(headers: dict[str, str]) -> bool:
        checked = client.get("/api/packshots/check", params={"brand": "Coca-Cola"}, headers=headers)
        return bool(checked.json()[0]["has_image"])

    assert not has_image(other_headers)  # org A's image is not org B's
    assert upload(client, other_headers, "Coca-Cola", image_bytes("PNG", (6, 4))).status_code == 201
    assert has_image(other_headers)
    assert mine.read_bytes() == before
    assert packshot_path(other.id, "Coca-Cola") != mine


def test_a_shared_seed_image_is_a_read_only_fallback(
    client: TestClient, org_headers: dict[str, str], org: Organization, tmp_path: Path
) -> None:
    seed = tmp_path / "packshots" / "pepsi.png"
    seed.parent.mkdir(parents=True)
    seed.write_bytes(image_bytes("PNG", (3, 3)))
    seeded = seed.read_bytes()
    assert packshot_path(org.id, "Pepsi") == seed
    assert upload(client, org_headers, "Pepsi", image_bytes("PNG", (9, 9))).status_code == 201
    own = packshot_path(org.id, "Pepsi")
    assert own is not None and own != seed  # the org's image now comes first
    assert seed.read_bytes() == seeded  # the seed is never written


def test_concurrent_uploads_for_one_brand_do_not_collide(
    client: TestClient, org_headers: dict[str, str], org: Organization, tmp_path: Path
) -> None:
    statuses: list[int] = []
    details: list[str] = []

    def send(size: int) -> None:
        response = upload(client, org_headers, "Coca-Cola", image_bytes("PNG", (size, size)))
        statuses.append(response.status_code)
        details.append(response.text)

    threads = [threading.Thread(target=send, args=(n,)) for n in range(2, 10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert statuses == [201] * 8, details
    assert [p.name for p in packshot_files(tmp_path)] == ["coca-cola.png"]  # no temp file left
    path = packshot_path(org.id, "Coca-Cola")
    assert path is not None
    with Image.open(path) as stored:
        stored.load()  # a whole image, never interleaved bytes


def test_an_image_over_40_megapixels_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    bomb = heavy_png(8000, 6000)  # 48 MP
    assert len(bomb) < MAX_PACKSHOT_BYTES
    response = upload(client, org_headers, "Tazz", bomb)
    assert response.status_code == 422
    assert "megapixels" in response.json()["detail"]
    assert packshot_files(tmp_path) == []


def test_only_png_and_jpeg_are_accepted(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    for fmt in ("GIF", "BMP", "WEBP", "TIFF"):
        response = upload(client, org_headers, "Tazz", image_bytes(fmt), f"x.{fmt.lower()}")
        assert response.status_code == 422, fmt
        assert response.json()["detail"] == "The file is not a PNG or JPEG image"
    # A fake extension does not matter: the decoder's format does, in both directions.
    assert upload(client, org_headers, "Tazz", image_bytes("GIF"), "x.png").status_code == 422
    assert upload(client, org_headers, "Tazz", image_bytes("PNG"), "x.gif").status_code == 201
    assert len(packshot_files(tmp_path)) == 1


def test_a_content_type_that_is_not_png_or_jpeg_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    response = client.post(
        "/api/packshots",
        data={"brand": "Tazz"},
        files={"file": ("p.png", image_bytes("PNG"), "image/gif")},
        headers=org_headers,
    )
    assert response.status_code == 422
    assert packshot_files(tmp_path) == []


def test_an_oversized_body_is_refused_before_it_is_read(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    body = b"\0" * (MAX_PACKSHOT_BYTES + 200_000)
    response = upload(client, org_headers, "Tazz", body)
    assert response.status_code == 413
    assert packshot_files(tmp_path) == []


def test_an_oversized_chunked_body_is_refused(
    client: TestClient, org_headers: dict[str, str], tmp_path: Path
) -> None:
    def chunks() -> Iterator[bytes]:
        yield b'--b\r\nContent-Disposition: form-data; name="brand"\r\n\r\nTazz\r\n'
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="p.png"\r\n\r\n'
        for _ in range(8):
            yield b"\0" * (1024 * 1024)

    response = client.post(
        "/api/packshots",
        content=chunks(),
        headers={**org_headers, "Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413
    assert packshot_files(tmp_path) == []


def test_a_rotated_jpeg_is_stored_upright(
    client: TestClient, org_headers: dict[str, str], org: Organization
) -> None:
    image = Image.new("RGB", (8, 4), "red")  # landscape pixels
    exif = Image.Exif()
    exif[0x0112] = 6  # the camera was turned: show it rotated 90 degrees
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    assert upload(client, org_headers, "Tazz", buffer.getvalue(), "p.jpg").status_code == 201
    path = packshot_path(org.id, "Tazz")
    assert path is not None
    with Image.open(path) as stored:
        assert stored.size == (4, 8)  # portrait: the orientation was applied
