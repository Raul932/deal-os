import io
from pathlib import Path

import pytest
from PIL import Image

from app.services.images import brand_slug, packshot_path, stamp_concept_preview


def _white_png(width: int = 1024, height: int = 576) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_stamp_keeps_size_and_marks_bottom_right() -> None:
    out = Image.open(io.BytesIO(stamp_concept_preview(_white_png()))).convert("RGB")
    assert out.size == (1024, 576)
    w, h = out.size
    corner = out.crop((int(w * 0.7), int(h * 0.92), w, h))
    gray = corner.convert("L").tobytes()
    assert any(v < 130 for v in gray), "no dark band in the bottom-right corner"
    # On the band, white text: bright pixels that sit between dark ones in the same row.
    row_w = corner.size[0]
    rows = [gray[i : i + row_w] for i in range(0, len(gray), row_w)]

    def text_inside_band(row: bytes) -> bool:
        dark = [i for i, v in enumerate(row) if v < 130]
        return bool(dark) and any(v > 230 for v in row[dark[0] : dark[-1]])

    assert any(text_inside_band(row) for row in rows), "no white text in the band"
    top_left = out.crop((0, 0, w // 2, h // 2))
    assert top_left.getextrema() == ((255, 255), (255, 255), (255, 255))


def test_stamp_is_png() -> None:
    assert stamp_concept_preview(_white_png()).startswith(b"\x89PNG")


def test_brand_slug_folds_and_strips() -> None:
    assert brand_slug("Coca-Cola") == "coca-cola"
    assert brand_slug("Banca Transilvania") == "banca-transilvania"
    assert brand_slug("Ursus Cooler!") == "ursus-cooler"
    assert brand_slug("Țuică") == "tuica"
    assert brand_slug("../x") == "x"


def test_packshot_path_found_and_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "packshots").mkdir()
    pepsi = tmp_path / "packshots" / "pepsi.png"
    pepsi.write_bytes(_white_png(8, 8))
    assert packshot_path("Pepsi") == pepsi
    assert packshot_path("Fanta") is None
    assert packshot_path("") is None
