import json
from typing import Any

import anthropic
import httpx2
import pytest

from app.services import llm
from app.services.cache import JsonValue
from app.services.llm import ClaudeClient, LlmConfigError, LlmError, strict_schema

SECRET = "sk-ant-test-secret-value"
SCHEMA: dict[str, JsonValue] = {"type": "object", "properties": {"x": {"type": "string"}}}


def message(*blocks: dict[str, Any], stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": list(blocks),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 3, "output_tokens": 5},
    }


def sdk(handler: Any) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key=SECRET,
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )


def test_strict_schema_closes_objects_and_drops_unsupported_constraints() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "concepts": {
                "type": "array",
                "minItems": 3,
                "maxItems": 3,
                "items": {"$ref": "#/$defs/Concept"},
            },
            "score": {"type": "number", "minimum": 0, "maximum": 1},
            "name": {"type": "string", "minLength": 1, "maxLength": 9},
            "tags": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        },
        "$defs": {
            "Concept": {
                "type": "object",
                "properties": {"id": {"enum": ["a", "b"], "type": "string"}},
                "additionalProperties": True,
            }
        },
    }
    out = strict_schema(schema)
    assert out["additionalProperties"] is False
    props: Any = out["properties"]
    assert "minItems" not in props["concepts"] and "maxItems" not in props["concepts"]
    assert props["tags"]["minItems"] == 1  # 0 and 1 are supported
    assert "minimum" not in props["score"] and "maximum" not in props["score"]
    assert "minLength" not in props["name"] and "maxLength" not in props["name"]
    concept: Any = out["$defs"]
    assert concept["Concept"]["additionalProperties"] is False
    assert concept["Concept"]["properties"]["id"]["enum"] == ["a", "b"]
    assert schema["properties"]["concepts"]["minItems"] == 3  # type: ignore[index]  # input untouched


def test_claude_client_sends_structured_output_and_fallback() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            200,
            json=message(
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": '{"x": "ok"}'},
            ),
        )

    client = ClaudeClient("claude-opus-5-5", sdk(handler))
    assert client.model_id == "claude-opus-5-5"
    assert client.generate("system text", "user text", SCHEMA) == '{"x": "ok"}'

    body = json.loads(seen[0].content)
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "system text"
    assert body["messages"] == [{"role": "user", "content": "user text"}]
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert body["output_config"]["effort"] == "low"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen[0].headers["anthropic-beta"]
    assert "thinking" not in body  # always on for this model; effort is the control


def test_claude_refusal_raises_llm_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=message(stop_reason="refusal"))

    with pytest.raises(LlmError, match="declined"):
        ClaudeClient("claude-opus-5-5", sdk(handler)).generate("s", "u", SCHEMA)


def test_claude_no_text_raises_llm_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=message(stop_reason="max_tokens"))

    with pytest.raises(LlmError, match="no answer"):
        ClaudeClient("claude-opus-5-5", sdk(handler)).generate("s", "u", SCHEMA)


@pytest.mark.parametrize(("status", "kind"), [(401, LlmConfigError), (500, LlmError)])
def test_claude_error_message_never_contains_key(status: int, kind: type[LlmError]) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status, json={"type": "error", "error": {"type": "x", "message": f"bad {SECRET}"}}
        )

    with pytest.raises(kind) as caught:
        ClaudeClient("claude-opus-5-5", sdk(handler)).generate("s", "u", SCHEMA)
    assert SECRET not in str(caught.value)
    if status != 401:  # a rejected key says "not set or invalid", with no status
        assert str(status) in str(caught.value)


def test_claude_missing_credentials_is_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_auth(*args: object, **kwargs: object) -> object:
        raise TypeError("Could not resolve authentication method. Expected one of api_key")

    messages: Any = type("M", (), {"create": staticmethod(no_auth)})()
    beta: Any = type("B", (), {"messages": messages})()
    fake: Any = type("Fake", (), {"beta": beta})()
    with pytest.raises(LlmConfigError, match="ANTHROPIC_API_KEY is not set"):
        ClaudeClient("claude-opus-5-5", fake).generate("s", "u", SCHEMA)


def test_strong_tier_is_claude_with_model_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # drop the autouse `client_for` stub: this test checks the real one
    monkeypatch.setattr(llm, "load_env", lambda: None)
    monkeypatch.setenv("CLAUDE_STRONG_MODEL", "claude-sonnet-5-5")
    client = llm.client_for("strong")
    assert isinstance(client, ClaudeClient)
    assert client.model_id == "claude-sonnet-5-5"
    monkeypatch.delenv("CLAUDE_STRONG_MODEL")
    assert llm.client_for("strong").model_id == "claude-opus-5-5"
