import base64
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import httpx2
import pytest
from pydantic import BaseModel, Field

from app.services import cache, llm
from app.services.cache import CacheMissError, JsonValue
from app.services.llm import (
    GeminiClient,
    LlmConfigError,
    LlmError,
    LlmValidationError,
    call_llm,
    call_vision_llm,
)

VALID = '{"name":"Rex","legs":4}'


class Pet(BaseModel):
    name: str
    legs: int


class FakeClient:
    """A ModelClient that returns canned answers and records each call."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str]] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append((system, user))
        return self.answers.pop(0)


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "pet.md").write_text("Describe the pet. Kinds: {kinds}.", encoding="utf-8")
    monkeypatch.setattr(llm, "PROMPTS_DIR", prompts)
    cache.reset_stats()


def test_valid_answer_returns_the_model() -> None:
    fake = FakeClient([VALID])
    pet = call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    assert pet == Pet(name="Rex", legs=4)
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == "Describe the pet. Kinds: dog."


def test_invalid_first_answer_retries_once_with_the_error() -> None:
    fake = FakeClient(['{"name":"Rex"}', VALID])
    pet = call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    assert pet.legs == 4
    assert len(fake.calls) == 2
    second_user = fake.calls[1][1]
    assert second_user.startswith("a dog")
    assert "failed validation" in second_user
    assert "legs" in second_user


def test_two_invalid_answers_raise() -> None:
    fake = FakeClient(["nope", '{"legs":"x"}'])
    with pytest.raises(LlmValidationError):
        call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    assert len(fake.calls) == 2
    again = FakeClient([VALID])
    call_llm("pet", "a dog", Pet, client=again, variables={"kinds": "dog"})
    assert len(again.calls) == 1


def test_second_identical_call_is_cached() -> None:
    fake = FakeClient([VALID, VALID])
    first = call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    second = call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    assert first == second
    assert len(fake.calls) == 1
    assert cache.stats.hits == 1


def test_demo_mode_miss_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    fake = FakeClient([VALID])
    with pytest.raises(CacheMissError):
        call_llm("pet", "a dog", Pet, client=fake, variables={"kinds": "dog"})
    assert fake.calls == []


def _gemini_body(text: str) -> dict[str, object]:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def test_gemini_request_shape_and_no_key_in_cache(tmp_path: Path) -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_gemini_body(VALID))

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    gemini = GeminiClient("gemini-x", "k-secret", http)
    pet = call_llm("pet", "a dog", Pet, client=gemini, variables={"kinds": "dog"})
    assert pet.name == "Rex"
    (request,) = seen
    assert request.method == "POST"
    assert str(request.url).endswith("/v1beta/models/gemini-x:generateContent")
    assert "k-secret" not in str(request.url)
    assert request.headers["x-goog-api-key"] == "k-secret"
    body = json.loads(request.content)
    assert "systemInstruction" in body
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "responseJsonSchema" in body["generationConfig"]
    files = list((tmp_path / "cache").rglob("*.json"))
    assert files
    for f in files:
        assert "k-secret" not in f.read_text(encoding="utf-8")


def test_gemini_429_and_empty_answer_raise_llm_error() -> None:
    def rate_limited(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(429, json={"error": {"message": "quota"}})

    def empty(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"candidates": []})

    for handler, needle in ((rate_limited, "rate limit"), (empty, "")):
        http = httpx2.Client(transport=httpx2.MockTransport(handler))
        gemini = GeminiClient("gemini-x", "k-secret", http)
        with pytest.raises(LlmError) as info:
            gemini.generate("system", "user", {"type": "object"})
        assert needle in str(info.value)
        assert "k-secret" not in str(info.value)


def test_missing_key_raises_config_error() -> None:
    with pytest.raises(LlmConfigError, match="GEMINI_API_KEY is not set"):
        GeminiClient("m", None).generate("system", "user", {"type": "object"})


PNG = b"\x89PNG\r\n\x1a\nfake-sheet-bytes"


class Spot(BaseModel):
    """Stands in for VisualFindings: a tile must be 0-8."""

    tile_index: int = Field(ge=0, le=8)


class FakeVision:
    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, list[bytes]]] = []

    @property
    def model_id(self) -> str:
        return "fake-vision"

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        self.calls.append((system, user, list(images)))
        return self.answers.pop(0)


def test_gemini_vision_body_has_inline_png() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_gemini_body('{"tile_index":4}'))

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    gemini = GeminiClient("gemini-x", "k-secret", http)
    spot = call_vision_llm("pet", "the sheet", [PNG], Spot, client=gemini)
    assert spot.tile_index == 4
    body = json.loads(seen[0].content)
    parts = body["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(parts[0]["inline_data"]["data"]) == PNG
    assert parts[1]["text"] == "the sheet"
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_vision_cache_key_has_hash_not_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[Mapping[str, JsonValue]] = []
    real_cached = llm.cached

    def spy(
        namespace: str,
        request: Mapping[str, JsonValue],
        fetch: Callable[[], JsonValue],
        *,
        refresh: bool = False,
    ) -> JsonValue:
        requests.append(request)
        return real_cached(namespace, request, fetch, refresh=refresh)

    monkeypatch.setattr(llm, "cached", spy)
    fake = FakeVision(['{"tile_index":1}', '{"tile_index":2}'])
    call_vision_llm("pet", "s", [PNG], Spot, client=fake)
    assert requests[0]["images"] == [hashlib.sha256(PNG).hexdigest()]
    encoded = base64.b64encode(PNG).decode()
    assert encoded not in json.dumps(requests[0])
    for f in (tmp_path / "cache").rglob("*.json"):
        assert encoded not in f.read_text(encoding="utf-8")
    assert call_vision_llm("pet", "s", [PNG], Spot, client=fake).tile_index == 1
    assert len(fake.calls) == 1
    assert call_vision_llm("pet", "s", [PNG + b"x"], Spot, client=fake).tile_index == 2
    assert len(fake.calls) == 2


def test_vision_retries_on_out_of_range_tile() -> None:  # Review Focus 3
    fake = FakeVision(['{"tile_index":9}', '{"tile_index":8}'])
    assert call_vision_llm("pet", "s", [PNG], Spot, client=fake).tile_index == 8
    assert len(fake.calls) == 2
    assert "failed validation" in fake.calls[1][1]
    assert fake.calls[1][2] == [PNG]


def test_vision_twice_invalid_raises_validation_error() -> None:
    fake = FakeVision(['{"tile_index":9}', '{"tile_index":-1}'])
    with pytest.raises(LlmValidationError):
        call_vision_llm("pet", "s", [PNG], Spot, client=fake)
