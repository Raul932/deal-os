import json
from collections.abc import Callable

import anthropic
import httpx2
import pytest

from app.services import llm
from app.services.cache import JsonValue
from app.services.llm import ClaudeClient, LlmConfigError, LlmError

REAL_CLIENT_FOR = llm.client_for

SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "legs": {"type": "integer"}},
    "required": ["name", "legs"],
}


def message(text: str, stop_reason: str = "end_turn") -> dict[str, JsonValue]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def sdk(handler: Callable[[httpx2.Request], httpx2.Response]) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key="k",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )


def claude(handler: Callable[[httpx2.Request], httpx2.Response]) -> ClaudeClient:
    return ClaudeClient("claude-opus-5-5", "k", sdk(handler))


def test_claude_sends_structured_output_request() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=message('{"name":"Rex","legs":4}'))

    answer = claude(handler).generate("the system", "the user", SCHEMA)

    assert answer == '{"name":"Rex","legs":4}'
    body = json.loads(seen[0].content)
    assert body["model"] == "claude-opus-5-5"
    assert "temperature" not in body
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert body["output_config"]["effort"] == "medium"
    assert body["system"] == "the system"
    assert body["messages"] == [{"role": "user", "content": "the user"}]
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen[0].headers["anthropic-beta"]


def test_strict_marks_nested_objects() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"pet": {"$ref": "#/$defs/Pet"}},
        "$defs": {"Pet": {"type": "object", "properties": {"n": {"type": "string"}}}},
    }
    strict = llm.strict_schema(schema)
    assert strict["additionalProperties"] is False
    defs = strict["$defs"]
    assert isinstance(defs, dict)
    pet = defs["Pet"]
    assert isinstance(pet, dict)
    assert pet["additionalProperties"] is False
    assert "additionalProperties" not in schema


def test_claude_missing_key_raises_config_error() -> None:
    with pytest.raises(LlmConfigError, match="ANTHROPIC_API_KEY is not set"):
        ClaudeClient("m", None).generate("s", "u", SCHEMA)


def test_claude_rate_limit() -> None:
    client = claude(lambda r: httpx2.Response(429, json={"type": "error"}))
    with pytest.raises(LlmError, match="Claude rate limit"):
        client.generate("s", "u", SCHEMA)


def test_claude_http_error() -> None:
    client = claude(lambda r: httpx2.Response(500, json={"type": "error"}))
    with pytest.raises(LlmError, match="Claude returned 500"):
        client.generate("s", "u", SCHEMA)


def test_claude_rejected_key() -> None:
    client = claude(lambda r: httpx2.Response(401, json={"type": "error"}))
    with pytest.raises(LlmConfigError, match="ANTHROPIC_API_KEY was rejected"):
        client.generate("s", "u", SCHEMA)


def test_claude_refusal() -> None:
    client = claude(lambda r: httpx2.Response(200, json=message("", "refusal")))
    with pytest.raises(LlmError, match="refused"):
        client.generate("s", "u", SCHEMA)


def test_claude_empty_answer() -> None:
    client = claude(lambda r: httpx2.Response(200, json=message("")))
    with pytest.raises(LlmError, match="no answer"):
        client.generate("s", "u", SCHEMA)


def test_claude_other_sdk_errors_become_llm_errors() -> None:
    def raises(error: Exception) -> ClaudeClient:
        def handler(request: httpx2.Request) -> httpx2.Response:
            raise error

        return claude(handler)

    for error in (httpx2.ConnectError("down"), httpx2.ReadTimeout("slow")):
        with pytest.raises(LlmError, match="Claude request failed"):
            raises(error).generate("s", "u", SCHEMA)
    request = httpx2.Request("POST", "https://x")
    sdk_error = anthropic.APIResponseValidationError(
        httpx2.Response(200, request=request), None, message="bad shape"
    )

    class Broken:
        def __getattr__(self, name: str) -> object:
            raise sdk_error

    with pytest.raises(LlmError, match="APIResponseValidationError"):
        ClaudeClient("m", "k", Broken()).generate("s", "u", SCHEMA)  # type: ignore[arg-type]


def test_claude_sdk_type_error_is_a_config_error() -> None:
    class NoKey:
        def __getattr__(self, name: str) -> object:
            raise TypeError("Could not resolve authentication method")

    with pytest.raises(LlmConfigError, match="ANTHROPIC_API_KEY"):
        ClaudeClient("m", "k", NoKey()).generate("s", "u", SCHEMA)  # type: ignore[arg-type]


def test_claude_sdk_has_a_timeout_and_one_retry() -> None:
    llm._claude_sdk.cache_clear()
    sdk = llm._claude_sdk("k")
    assert sdk.timeout == llm.CLAUDE_TIMEOUT_S and sdk.max_retries == 1
    llm._claude_sdk.cache_clear()


def test_strong_tier_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("CLAUDE_STRONG_MODEL", raising=False)
    assert REAL_CLIENT_FOR("strong").model_id == "claude-opus-5-5"
