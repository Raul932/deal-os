"""`POST /api/slots/{id}/preview`: watermarked, cached, stored on the slot (#27, Task 3)."""

import io
import json
import logging
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from PIL import Image

from app.models.schemas import Organization, ProductionAnalysis, Slot
from app.services.images import ImageClient
from app.services.llm import LlmError
from app.services.orgs import create_org
from app.services.previews import (
    PreviewError,
    generate_still,
    still_key,
    still_rel_path,
    write_atomically,
)
from app.services.slots import save_analysis
from tests.test_slots_api import UNSAFE_SPOT
from tests.test_slots_service import DRINK, FOOD, SCENES_A, production


def png(color: str = "#808080", size: tuple[int, int] = (320, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


RAW = png()


class FakeImages:
    def __init__(self, fail: bool = False, message: str = "Gemini image: returned 500") -> None:
        self.calls: list[tuple[str, bytes | None]] = []
        self.fail = fail
        self.message = message

    @property
    def model_id(self) -> str:
        return "fake-image"

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        self.calls.append((prompt, reference_png))
        if self.fail:
            raise LlmError(self.message)
        return RAW


@pytest.fixture
def fake(use_image: list[ImageClient]) -> FakeImages:
    images = FakeImages()
    use_image.append(images)
    return images


@pytest.fixture
def packshot(tmp_path: Path) -> bytes:
    data = png("red", (40, 40))
    (tmp_path / "packshots").mkdir(exist_ok=True)
    (tmp_path / "packshots" / "pepsi.png").write_bytes(data)
    return data


@pytest.fixture
def slot_ids(conn: sqlite3.Connection, org: Organization) -> dict[str, int]:
    """Org A's Script A production: food (scene 1), soft drinks (scene 3), a flagged spot (4)."""
    pid = production(conn, org)
    save_analysis(conn, pid, SCENES_A, [FOOD, DRINK, UNSAFE_SPOT])
    rows = conn.execute(
        "SELECT id, category FROM placement_slots WHERE production_id = ?", (pid,)
    ).fetchall()
    return {r["category"]: r["id"] for r in rows}


def post(
    client: TestClient, headers: dict[str, str], slot_id: int, brand: str, variant: str
) -> Response:
    return client.post(
        f"/api/slots/{slot_id}/preview",
        json={"brand": brand, "variant": variant},
        headers=headers,
    )


def stored(conn: sqlite3.Connection, slot_id: int) -> list[dict[str, str]]:
    raw = conn.execute(
        "SELECT preview_paths_json FROM placement_slots WHERE id = ?", (slot_id,)
    ).fetchone()[0]
    return json.loads(raw)


def test_preview_writes_file_and_stores_path(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    response = post(client, org_headers, sid, "Pepsi", "hero")
    assert response.status_code == 200, response.text
    path = f"media/previews/slot-{sid}-pepsi-hero.png"
    assert response.json() == {
        "slot_id": sid,
        "brand": "Pepsi",
        "variant": "hero",
        "image_url": f"http://testserver/{path}",
    }
    assert (tmp_path / path).is_file()
    image = client.get(f"/{path}")
    assert image.status_code == 200
    assert image.content.startswith(b"\x89PNG")
    assert stored(conn, sid) == [{"brand": "Pepsi", "variant": "hero", "path": path}]

    pid = conn.execute("SELECT production_id FROM placement_slots WHERE id = ?", (sid,)).fetchone()[
        0
    ]
    analysis = ProductionAnalysis.model_validate(
        client.get(f"/api/productions/{pid}", headers=org_headers).json()
    )
    (slot,) = [s for s in analysis.slots if s.id == sid]
    assert [p.image_url for p in slot.previews] == [f"http://testserver/{path}"]


def test_preview_sends_packshot_and_scene_prompt(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    post(client, org_headers, slot_ids["soft_drinks"], "Pepsi", "subtle")
    ((prompt, reference),) = fake.calls
    assert reference == packshot
    assert SCENES_A[2].heading in prompt
    assert "TUDOR" in prompt
    assert "in the background, on a table, partly out of focus" in prompt


def test_preview_is_stamped(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    post(client, org_headers, sid, "Pepsi", "hero")
    saved = Image.open(tmp_path / f"media/previews/slot-{sid}-pepsi-hero.png").convert("RGB")
    raw = Image.open(io.BytesIO(RAW)).convert("RGB")
    assert saved.size == raw.size
    w, h = saved.size
    box = (int(w * 0.6), int(h * 0.85), w, h)
    assert saved.crop(box).tobytes() != raw.crop(box).tobytes()
    assert (
        saved.crop((0, 0, w // 2, h // 2)).tobytes() == raw.crop((0, 0, w // 2, h // 2)).tobytes()
    )


def test_preview_second_call_served_from_cache(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sid = slot_ids["soft_drinks"]
    caplog.set_level(logging.INFO, logger="app")
    first = post(client, org_headers, sid, "Pepsi", "hero").json()
    second = post(client, org_headers, sid, "Pepsi", "hero").json()
    assert first == second
    assert len(fake.calls) == 1
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("preview ")]
    assert len(lines) == 2
    assert lines[0].endswith("cached=False") and " took " in lines[0]
    assert lines[1].endswith("cached=True")


def test_preview_cache_ignores_brand_case(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    sid = slot_ids["soft_drinks"]
    post(client, org_headers, sid, "pepsi", "hero")
    second = post(client, org_headers, sid, "Pepsi", "hero")
    assert second.status_code == 200
    assert len(fake.calls) == 1
    assert len(stored(conn, sid)) == 1


def test_preview_regenerates_missing_file(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    path = tmp_path / f"media/previews/slot-{sid}-pepsi-hero.png"
    post(client, org_headers, sid, "Pepsi", "hero")
    path.unlink()
    again = post(client, org_headers, sid, "Pepsi", "hero")
    assert again.status_code == 200
    assert path.is_file()
    assert (
        client.get(again.json()["image_url"].removeprefix("http://testserver")).status_code == 200
    )
    assert len(stored(conn, sid)) == 1
    # The raw image comes back from data/cache/images: the model is not asked twice.
    assert len(fake.calls) == 1


def test_preview_subtle_and_hero_are_separate(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    sid = slot_ids["soft_drinks"]
    subtle = post(client, org_headers, sid, "Pepsi", "subtle").json()
    hero = post(client, org_headers, sid, "Pepsi", "hero").json()
    assert subtle["image_url"] != hero["image_url"]
    assert len(fake.calls) == 2
    assert [e["variant"] for e in stored(conn, sid)] == ["subtle", "hero"]


def test_preview_missing_packshot_422(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
) -> None:
    response = post(client, org_headers, slot_ids["soft_drinks"], "Ursus Cooler!", "hero")
    assert response.status_code == 422
    assert "data/packshots/ursus-cooler.png" in response.json()["detail"]
    assert fake.calls == []


def test_preview_other_org_404(
    client: TestClient,
    conn: sqlite3.Connection,
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    other = create_org(conn, "Other Org")
    response = post(client, {"X-Org-Id": str(other.id)}, slot_ids["soft_drinks"], "Pepsi", "hero")
    assert response.status_code == 404
    assert fake.calls == []


def test_preview_internal_slot_409(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    sid = slot_ids["food_delivery"]
    with conn:
        conn.execute(
            "UPDATE placement_slots SET is_internal = 1, internal_kind = 'music_sync' WHERE id = ?",
            (sid,),
        )
    assert post(client, org_headers, sid, "Pepsi", "hero").status_code == 409


def test_preview_flagged_slot_409(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    assert post(client, org_headers, slot_ids["beverages"], "Pepsi", "hero").status_code == 409
    assert fake.calls == []


def test_preview_rejected_slot_409(
    client: TestClient,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    sid = slot_ids["soft_drinks"]
    client.patch(f"/api/slots/{sid}", json={"status": "rejected"}, headers=org_headers)
    assert post(client, org_headers, sid, "Pepsi", "hero").status_code == 409
    assert fake.calls == []


def test_preview_model_failure_502(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    use_image: list[ImageClient],
    packshot: bytes,
    tmp_path: Path,
) -> None:
    use_image.append(FakeImages(fail=True))
    sid = slot_ids["soft_drinks"]
    response = post(client, org_headers, sid, "Pepsi", "hero")
    assert response.status_code == 502
    assert "Gemini image" in response.json()["detail"]
    assert stored(conn, sid) == []
    assert not (tmp_path / "media" / "previews").exists()


def test_preview_non_image_answer_502_and_not_cached(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    use_image: list[ImageClient],
    packshot: bytes,
    tmp_path: Path,
) -> None:
    class Junk(FakeImages):
        def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
            self.calls.append((prompt, reference_png))
            return b"not an image"

    junk = Junk()
    use_image.append(junk)
    sid = slot_ids["soft_drinks"]
    response = post(client, org_headers, sid, "Pepsi", "hero")
    assert response.status_code == 502
    assert len(junk.calls) == 2
    assert stored(conn, sid) == []
    use_image.append(FakeImages())  # a good answer on the next try: nothing bad was cached
    assert post(client, org_headers, sid, "Pepsi", "hero").status_code == 200


def test_preview_blocked_brand_422(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    packshot: bytes,
) -> None:
    sid = slot_ids["soft_drinks"]
    with conn:
        conn.execute(
            "UPDATE placement_slots SET blocked_brands_json = ? WHERE id = ?",
            (json.dumps([{"brand": "Pepsi", "reason": "Cast conflict"}]), sid),
        )
    response = post(client, org_headers, sid, "pepsi", "hero")
    assert response.status_code == 422
    assert fake.calls == []
    assert stored(conn, sid) == []


def test_concurrent_variants_both_stored(
    client: TestClient,
    conn: sqlite3.Connection,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    use_image: list[ImageClient],
    packshot: bytes,
) -> None:
    """The hero preview is saved while the subtle one is still being generated."""
    sid = slot_ids["soft_drinks"]

    class Racing(FakeImages):
        def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
            if "background" in prompt and not self.calls:
                self.calls.append((prompt, reference_png))
                assert post(client, org_headers, sid, "Pepsi", "hero").status_code == 200
            return super().generate_image(prompt, reference_png)

    use_image.append(Racing())
    assert post(client, org_headers, sid, "Pepsi", "subtle").status_code == 200
    assert sorted(e["variant"] for e in stored(conn, sid)) == ["hero", "subtle"]


def production_slot(
    client: TestClient, headers: dict[str, str], conn: sqlite3.Connection, sid: int
) -> Slot:
    pid = conn.execute("SELECT production_id FROM placement_slots WHERE id = ?", (sid,)).fetchone()[
        0
    ]
    analysis = ProductionAnalysis.model_validate(
        client.get(f"/api/productions/{pid}", headers=headers).json()
    )
    (slot,) = [s for s in analysis.slots if s.id == sid]
    return slot


def _still_args(conn: sqlite3.Connection, sid: int) -> tuple[int, int, str, str, str | None]:
    row = conn.execute("SELECT * FROM placement_slots WHERE id = ?", (sid,)).fetchone()
    return (
        row["production_id"],
        row["scene_number"],
        row["scene_heading"],
        row["category"],
        row["integration_level"],
    )


def test_still_is_made_again_when_the_slot_changes(
    conn: sqlite3.Connection,
    org: Organization,
    slot_ids: dict[str, int],
    fake: FakeImages,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    first = generate_still(conn, org.id, sid, "http://testserver/", fake)
    with conn:
        conn.execute("UPDATE placement_slots SET category = 'snacks' WHERE id = ?", (sid,))
    second = generate_still(conn, org.id, sid, "http://testserver/", fake)
    assert first != second
    assert len(fake.calls) == 2
    stored = conn.execute("SELECT still_path FROM placement_slots WHERE id = ?", (sid,)).fetchone()
    assert second.endswith(stored[0])


def test_write_atomically_leaves_no_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "media" / "x.png"
    write_atomically(target, b"one")
    write_atomically(target, b"two")
    assert target.read_bytes() == b"two"
    assert [p.name for p in target.parent.iterdir()] == ["x.png"]


def test_write_atomically_keeps_old_file_when_the_move_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "x.png"
    target.write_bytes(b"old")

    def boom(src: object, dst: object) -> None:
        raise OSError("disk")

    monkeypatch.setattr("app.services.previews.os.replace", boom)
    with pytest.raises(OSError):
        write_atomically(target, b"new")
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["x.png"]


def test_still_is_made_once_and_stamped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
    tmp_path: Path,
) -> None:
    sid = slot_ids["soft_drinks"]
    url = generate_still(conn, org.id, sid, "http://testserver/", fake)
    path = still_rel_path(sid, still_key(*_still_args(conn, sid)))
    assert url == f"http://testserver/{path}"
    ((prompt, reference),) = fake.calls
    assert reference is None
    assert "unbranded soft drinks product" in prompt
    saved = (tmp_path / path).read_bytes()
    assert saved != RAW and saved.startswith(b"\x89PNG")
    assert (
        conn.execute("SELECT still_path FROM placement_slots WHERE id = ?", (sid,)).fetchone()[0]
        == path
    )

    assert generate_still(conn, org.id, sid, "http://testserver/", fake) == url
    assert len(fake.calls) == 1
    assert production_slot(client, org_headers, conn, sid).still_url == url
    assert production_slot(client, org_headers, conn, slot_ids["food_delivery"]).still_url is None


def test_still_refused_for_unsafe_internal_rejected(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    slot_ids: dict[str, int],
    fake: FakeImages,
) -> None:
    with conn:
        conn.execute(
            "UPDATE placement_slots SET is_internal = 1, internal_kind = 'music_sync' WHERE id = ?",
            (slot_ids["food_delivery"],),
        )
    client.patch(
        f"/api/slots/{slot_ids['soft_drinks']}", json={"status": "rejected"}, headers=org_headers
    )
    for sid in slot_ids.values():
        with pytest.raises(PreviewError) as info:
            generate_still(conn, org.id, sid, "http://testserver/", fake)
        assert info.value.status == 409
    assert fake.calls == []


def test_still_other_org_is_404(
    conn: sqlite3.Connection, slot_ids: dict[str, int], fake: FakeImages
) -> None:
    other = create_org(conn, "Other Org")
    with pytest.raises(PreviewError) as info:
        generate_still(conn, other.id, slot_ids["soft_drinks"], "http://testserver/", fake)
    assert info.value.status == 404
    assert fake.calls == []
