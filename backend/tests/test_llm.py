import base64
import copy
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import BaseModel, Field

from app.models.schemas import SceneRewrite
from app.services import cache, llm
from app.services.cache import CacheMissError, JsonValue
from app.services.llm import (
    DEFAULT_STRONG_MODEL,
    ClaudeClient,
    GeminiClient,
    LlmConfigError,
    LlmError,
    LlmValidationError,
    call_llm,
    call_vision_llm,
    strict_schema,
)
from app.services.llm import client_for as real_client_for  # the real one, before the autouse patch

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


# --- Claude, the strong tier ---------------------------------------------------------------

SECRET = "sk-ant-test-secret"


class Owner(BaseModel):
    pet: Pet


class FakeMessages:
    def __init__(self, reply: object | Exception) -> None:
        self.reply = reply
        self.kwargs: dict[str, object] = {}

    def create(self, **kwargs: object) -> object:
        self.kwargs = kwargs
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def fake_sdk(reply: object | Exception) -> tuple[anthropic.Anthropic, FakeMessages]:
    messages = FakeMessages(reply)
    sdk = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return sdk, messages  # pyright: ignore[reportReturnType]


def stub_message(text: str | None, stop_reason: str = "end_turn") -> object:
    content = [SimpleNamespace(type="text", text=text)] if text is not None else []
    return SimpleNamespace(stop_reason=stop_reason, content=content)


def status_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request, json={"error": {"message": SECRET}})
    return cls(SECRET, response=response, body=None)  # pyright: ignore[reportArgumentType]


def test_strict_schema_closes_every_object() -> None:
    schema: dict[str, JsonValue] = Owner.model_json_schema()  # pyright: ignore[reportAssignmentType]
    before = copy.deepcopy(schema)
    strict = strict_schema(schema)
    assert strict["additionalProperties"] is False
    defs = strict["$defs"]
    assert isinstance(defs, dict)
    pet = defs["Pet"]
    assert isinstance(pet, dict) and pet["additionalProperties"] is False
    assert schema == before
    rewrite = strict_schema(SceneRewrite.model_json_schema())  # pyright: ignore[reportArgumentType]
    assert rewrite["additionalProperties"] is False


def test_claude_generate_sends_structured_request() -> None:
    sdk, messages = fake_sdk(stub_message(VALID))
    schema: dict[str, JsonValue] = Pet.model_json_schema()  # pyright: ignore[reportAssignmentType]
    assert ClaudeClient("claude-opus-5-5", sdk).generate("SYS", "USER", schema) == VALID
    kwargs = messages.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["system"] == "SYS"
    assert kwargs["messages"] == [{"role": "user", "content": "USER"}]
    assert kwargs["max_tokens"] == 16000
    assert kwargs["output_config"] == {
        "format": {"type": "json_schema", "schema": strict_schema(schema)},
        "effort": "low",
    }
    assert kwargs["betas"] == ["server-side-fallback-2026-07-01"]
    assert kwargs["fallbacks"] == "default"


def test_claude_refusal_and_empty_answer_raise() -> None:
    sdk, _ = fake_sdk(stub_message(None, stop_reason="refusal"))
    with pytest.raises(LlmError, match="declined"):
        ClaudeClient("m", sdk).generate("s", "u", {})
    sdk, _ = fake_sdk(stub_message(None))
    with pytest.raises(LlmError, match="no answer"):
        ClaudeClient("m", sdk).generate("s", "u", {})


def test_claude_auth_error_is_config_error() -> None:
    sdk, _ = fake_sdk(status_error(anthropic.AuthenticationError, 401))
    with pytest.raises(LlmConfigError) as auth:
        ClaudeClient("m", sdk).generate("s", "u", {})
    sdk, _ = fake_sdk(status_error(anthropic.RateLimitError, 429))
    with pytest.raises(LlmError, match="try again") as limit:
        ClaudeClient("m", sdk).generate("s", "u", {})
    sdk, _ = fake_sdk(status_error(anthropic.InternalServerError, 500))
    with pytest.raises(LlmError, match="500") as server:
        ClaudeClient("m", sdk).generate("s", "u", {})
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    sdk, _ = fake_sdk(anthropic.APIConnectionError(message=SECRET, request=request))
    with pytest.raises(LlmError, match="request failed") as conn:
        ClaudeClient("m", sdk).generate("s", "u", {})
    for error in (auth, limit, server, conn):
        assert SECRET not in str(error.value)
        assert error.value.__cause__ is None


def test_client_for_strong_is_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "load_env", lambda: None)
    monkeypatch.delenv("CLAUDE_STRONG_MODEL", raising=False)
    client = real_client_for("strong")
    assert isinstance(client, ClaudeClient)
    assert client.model_id == DEFAULT_STRONG_MODEL == "claude-opus-5-5"
    monkeypatch.setenv("CLAUDE_STRONG_MODEL", "claude-sonnet-5-5")
    assert real_client_for("strong").model_id == "claude-sonnet-5-5"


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


def _sent_config(gemini_factory: Callable[[httpx2.Client], GeminiClient]) -> dict[str, object]:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_gemini_body(VALID))

    gemini_factory(httpx2.Client(transport=httpx2.MockTransport(handler))).generate(
        "system", "user", {"type": "object"}
    )
    return json.loads(seen[0].content)["generationConfig"]


def test_gemini_sends_a_thinking_level_when_set() -> None:
    # The ad check (#183) reads a whole transcript: default thinking took 9.6-16 s, "low" 2.8 s.
    config = _sent_config(lambda http: GeminiClient("m", "k", http, thinking_level="low"))
    assert config["thinkingConfig"] == {"thinkingLevel": "low"}


def test_gemini_leaves_thinking_to_the_model_by_default() -> None:
    assert "thinkingConfig" not in _sent_config(lambda http: GeminiClient("m", "k", http))


def test_client_for_passes_the_thinking_level_to_gemini() -> None:
    client = real_client_for("fast", thinking_level="low")
    assert isinstance(client, GeminiClient) and client.thinking_level == "low"
