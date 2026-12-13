import base64
import io
import json
from pathlib import Path

import httpx2
import pytest
from PIL import Image

from app.models.schemas import Scene
from app.services.images import (
    GeminiImageClient,
    brand_slug,
    generate_image_cached,
    packshot_path,
    preview_prompt,
    stamp_concept_preview,
    still_prompt,
)
from app.services.llm import LlmConfigError, LlmError
from app.services.scenes import split_by_headings

SCRIPT_A = (Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt").read_text(
    encoding="utf-8"
)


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
    assert packshot_path(1, "Pepsi") == pepsi
    assert packshot_path(1, "Fanta") is None
    assert packshot_path(1, "") is None


def _scene_6() -> Scene:
    return split_by_headings(SCRIPT_A)[5]


def test_prompt_subtle_and_hero() -> None:
    scene = _scene_6()
    subtle = preview_prompt(scene, ["Ioana"], "subtle")
    hero = preview_prompt(scene, ["Ioana"], "hero")
    assert scene.heading in subtle and scene.heading in hero
    assert "in the background, on a table, partly out of focus" in subtle
    assert "held by the main character, label readable, in focus" in hero
    assert "Ioana" in subtle


def test_prompt_cuts_long_scene_text_and_defaults_characters() -> None:
    long = Scene(scene_number=1, heading="INT. CLUB — NOAPTE", text="word " * 400)
    prompt = preview_prompt(long, [], "subtle")
    description = prompt.split("INT. CLUB — NOAPTE.\n", 1)[1].split(". Characters:", 1)[0]
    assert 0 < len(description) <= 800
    assert not description.endswith(" ")
    assert "two young adults" in prompt


def _image_answer(png: bytes) -> dict[str, object]:
    data = base64.b64encode(png).decode("ascii")
    return {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "here"},
                        {"inlineData": {"mimeType": "image/png", "data": data}},
                    ]
                }
            }
        ]
    }


def test_gemini_image_sends_packshot_as_reference() -> None:
    packshot = _white_png(8, 8)
    answer = _white_png(16, 9)
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_image_answer(answer))

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    client = GeminiImageClient("img-x", "k-secret", http)
    assert client.generate_image("a prompt", packshot) == answer
    (request,) = seen
    assert str(request.url).endswith("/v1beta/models/img-x:generateContent")
    assert "k-secret" not in str(request.url)
    assert request.headers["x-goog-api-key"] == "k-secret"
    body = json.loads(request.content)
    assert body["contents"][0]["parts"] == [
        {"text": "a prompt"},
        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(packshot).decode()}},
    ]
    assert body["generationConfig"]["responseModalities"] == ["IMAGE"]


def test_gemini_image_no_image_part_raises() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]})

    def failing(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={})

    for h in (handler, failing):
        client = GeminiImageClient(
            "img-x", "k-secret", httpx2.Client(transport=httpx2.MockTransport(h))
        )
        with pytest.raises(LlmError) as info:
            client.generate_image("p", b"png")
        assert "k-secret" not in str(info.value)


def test_gemini_image_missing_key_raises() -> None:
    with pytest.raises(LlmConfigError):
        GeminiImageClient("img-x", None).generate_image("p", b"png")


class CountingImages:
    def __init__(self) -> None:
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "fake-image"

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        self.calls += 1
        return _white_png(16, 9)


def test_generate_image_cached_calls_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = CountingImages()
    first = generate_image_cached("p", b"packshot-a", fake)
    second = generate_image_cached("p", b"packshot-a", fake)
    assert fake.calls == 1
    assert first == second == _white_png(16, 9)
    generate_image_cached("p", b"packshot-b", fake)
    assert fake.calls == 2
    assert list((tmp_path / "cache" / "images").glob("*.json"))


def test_real_image_client_is_blocked_in_tests() -> None:
    from app.api.deps import image_gen

    with pytest.raises(AssertionError, match="real image model"):
        image_gen().generate_image("p", b"png")


def test_gemini_image_skips_thought_parts() -> None:
    draft, final = _white_png(8, 8), _white_png(16, 9)

    def part(data: bytes, thought: bool) -> dict[str, object]:
        out: dict[str, object] = {
            "inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}
        }
        if thought:
            out["thought"] = True
        return out

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = {"candidates": [{"content": {"parts": [part(draft, True), part(final, False)]}}]}
        return httpx2.Response(200, json=body)

    client = GeminiImageClient("img-x", "k", httpx2.Client(transport=httpx2.MockTransport(handler)))
    assert client.generate_image("p", b"png") == final


class BadThenGood:
    def __init__(self, answers: list[bytes]) -> None:
        self.answers = answers
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "fake-image"

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        self.calls += 1
        return self.answers[min(self.calls - 1, len(self.answers) - 1)]


def test_non_image_answer_is_retried_and_never_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    good = _white_png(16, 9)
    fake = BadThenGood([b"<html>not an image</html>", good])
    assert generate_image_cached("p", b"pack", fake) == good
    assert fake.calls == 2
    assert generate_image_cached("p", b"pack", fake) == good  # from the cache
    assert fake.calls == 2

    always_bad = BadThenGood([b"junk"])
    with pytest.raises(LlmError):
        generate_image_cached("other", b"pack", always_bad)
    assert always_bad.calls == 2
    with pytest.raises(LlmError):
        generate_image_cached("other", b"pack", always_bad)
    assert always_bad.calls == 4  # nothing was cached


def test_generate_image_cached_without_packshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    seen: list[bytes | None] = []

    class Recording(CountingImages):
        def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
            seen.append(reference_png)
            return super().generate_image(prompt, reference_png)

    fake = Recording()
    generate_image_cached("p", None, fake)
    generate_image_cached("p", None, fake)
    assert seen == [None]
    generate_image_cached("p", b"packshot-a", fake)
    assert seen == [None, b"packshot-a"]


def test_gemini_image_without_reference_sends_text_only() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=_image_answer(_white_png(16, 9)))

    client = GeminiImageClient("img-x", "k", httpx2.Client(transport=httpx2.MockTransport(handler)))
    client.generate_image("a still", None)
    assert bodies[0]["contents"] == [{"role": "user", "parts": [{"text": "a still"}]}]


def test_still_prompt_names_category_not_brand() -> None:
    prompt = still_prompt(_scene_6(), ["ANDA"], "soft_drinks", "hero")
    assert "soft drinks" in prompt
    assert "unbranded" in prompt
    assert "ANDA" in prompt
    assert "held by the main character" in prompt
