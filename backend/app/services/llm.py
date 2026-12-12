"""Every LLM call in the app goes through `call_llm`: render the prompt, ask the model for JSON
that matches a Pydantic schema, validate it, retry once with the validation error, and cache
only a validated answer. The API key is added at send time, so it never reaches the cache key,
a cache file or an error message."""

import os
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol, TypeVar, cast

import anthropic
import httpx2
from anthropic.types.beta import BetaOutputConfigParam
from pydantic import BaseModel, ValidationError

from app.config import load_env
from app.services.cache import JsonValue, as_dict, as_list, as_str, cached

Tier = Literal["fast", "strong"]
M = TypeVar("M", bound=BaseModel)

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_FAST_MODEL = "gemini-3.8-flash"
DEFAULT_STRONG_MODEL = "claude-opus-5-5"
CLAUDE_MAX_TOKENS = 16000
CLAUDE_TIMEOUT_S = 60.0
CLAUDE_MAX_RETRIES = 1
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LlmError(RuntimeError):
    """An LLM call failed. Messages name the provider and status only, never a key."""


class LlmConfigError(LlmError):
    """The API key for the tier is not set."""


class LlmValidationError(LlmError):
    """The model answered twice with JSON that does not match the schema."""


class ModelClient(Protocol):
    @property
    def model_id(self) -> str: ...

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str: ...


class GeminiClient:
    """Gemini `generateContent` over REST, with structured JSON output."""

    def __init__(
        self, model_id: str, api_key: str | None, http: httpx2.Client | None = None
    ) -> None:
        self._model = model_id
        self._key = api_key
        self._http = http or httpx2.Client(timeout=60)

    @property
    def model_id(self) -> str:
        return self._model

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if not self._key:
            raise LlmConfigError("GEMINI_API_KEY is not set")
        body: dict[str, JsonValue] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        }
        try:
            response = self._http.post(
                f"{GEMINI_URL}/models/{self._model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self._key},
            )
        except httpx2.HTTPError as error:
            raise LlmError(f"Gemini request failed: {type(error).__name__}") from None
        if response.status_code == 429:
            raise LlmError("Gemini rate limit: try again in a minute")
        if response.status_code >= 300:
            raise LlmError(f"Gemini returned {response.status_code}")
        try:
            data = cast(JsonValue, response.json())
        except ValueError:
            raise LlmError("Gemini returned a body that is not JSON") from None
        candidates = as_list(as_dict(data).get("candidates"))
        parts = (
            as_list(as_dict(as_dict(candidates[0]).get("content")).get("parts"))
            if candidates
            else []
        )
        text = "".join(t for p in parts if (t := as_str(as_dict(p).get("text"))))
        if not text:
            raise LlmError("Gemini returned no answer (blocked or empty)")
        return text


# Constraints Claude's structured output does not accept. Pydantic still enforces them when the
# answer is validated, so a breach costs the one retry, as with any invalid answer.
_UNSUPPORTED = (
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "maxItems",
)


def strict_schema(schema: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """A copy of a Pydantic JSON schema that Claude's structured output accepts: every object
    (those under `$defs` included) closed with `additionalProperties: false`, numeric and length
    limits dropped, and `minItems` kept only when it is 0 or 1."""

    def walk(node: JsonValue) -> JsonValue:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, JsonValue] = {}
        for key, value in node.items():
            if key in _UNSUPPORTED:
                continue
            if key == "minItems" and isinstance(value, int) and value > 1:
                continue
            out[key] = value if key in ("enum", "const", "required") else walk(value)
        if out.get("type") == "object" or "properties" in out:
            out["additionalProperties"] = False
        return out

    return cast(dict[str, JsonValue], walk(schema))


class ClaudeClient:
    """Claude Messages API through the `anthropic` SDK, with structured JSON output, low
    effort and the server-side refusal fallback. The SDK reads `ANTHROPIC_API_KEY` (or an
    `ant auth login` profile) itself; it is built on the first call."""

    def __init__(self, model_id: str, sdk: anthropic.Anthropic | None = None) -> None:
        self._model = model_id
        self._sdk = sdk

    @property
    def model_id(self) -> str:
        return self._model

    def _client(self) -> anthropic.Anthropic:
        if self._sdk is None:
            try:
                self._sdk = anthropic.Anthropic(
                    timeout=CLAUDE_TIMEOUT_S, max_retries=CLAUDE_MAX_RETRIES
                )
            except anthropic.AnthropicError:
                raise LlmConfigError("ANTHROPIC_API_KEY is not set") from None
        return self._sdk

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        sdk = self._client()
        output_config: BetaOutputConfigParam = {
            "format": {"type": "json_schema", "schema": dict(strict_schema(schema))},
            "effort": "low",
        }
        try:
            message = sdk.beta.messages.create(
                model=self._model,
                max_tokens=CLAUDE_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config=output_config,
                betas=[CLAUDE_FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            raise LlmConfigError("ANTHROPIC_API_KEY is not set or invalid") from None
        except anthropic.RateLimitError:
            raise LlmError("Claude rate limit: try again in a minute") from None
        except anthropic.APIStatusError as error:
            raise LlmError(f"Claude returned {error.status_code}") from None
        except anthropic.APIConnectionError:
            raise LlmError("Claude request failed") from None
        except anthropic.AnthropicError:
            raise LlmError("Claude request failed") from None
        except TypeError:
            # The SDK raises a plain TypeError at send time when it has no credential.
            raise LlmConfigError("ANTHROPIC_API_KEY is not set") from None
        if message.stop_reason == "refusal":
            raise LlmError("Claude declined the request")
        text = "".join(block.text for block in message.content if block.type == "text")
        if not text:
            raise LlmError("Claude returned no answer")
        return text


@lru_cache(maxsize=1)
def _shared_http() -> httpx2.Client:
    """One connection pool for every Gemini client in the process."""
    return httpx2.Client(timeout=60)


def client_for(tier: Tier) -> ModelClient:
    """The client for a tier. A missing key surfaces at `generate`, not here."""
    load_env()
    if tier == "strong":
        return ClaudeClient(os.environ.get("CLAUDE_STRONG_MODEL") or DEFAULT_STRONG_MODEL)
    model = os.environ.get("GEMINI_FAST_MODEL") or DEFAULT_FAST_MODEL
    return GeminiClient(model, os.environ.get("GEMINI_API_KEY") or None, _shared_http())


def load_prompt(name: str, **variables: str) -> str:
    """`app/prompts/<name>.md` with `{placeholders}` filled from `variables`."""
    template = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    return template.format_map(variables) if variables else template


def _retry_text(user: str, answer: str, error: ValueError) -> str:
    return (
        f"{user}\n\nYour previous answer:\n{answer}\n\nIt failed validation:\n{error}"
        "\n\nReturn corrected JSON only."
    )


def call_llm(
    prompt: str,
    user: str,
    schema: type[M],
    tier: Tier = "fast",
    *,
    client: ModelClient | None = None,
    variables: Mapping[str, str] | None = None,
    refresh: bool = False,
    check: Callable[[M], None] | None = None,
) -> M:
    """Asks the model for a `schema` instance. One retry on a validation failure; only a valid
    answer is cached. `check` runs after the schema validation: it raises `ValueError` to
    reject an answer, which then retries and is not cached; an older cached answer that fails
    it is asked for again. `DEMO_MODE=1` with a cache miss raises `CacheMissError`."""
    model = client or client_for(tier)
    system = load_prompt(prompt, **dict(variables or {}))
    json_schema = cast(dict[str, JsonValue], schema.model_json_schema())

    def parse(answer: str) -> M:
        parsed = schema.model_validate_json(answer)
        if check is not None:
            check(parsed)
        return parsed

    def fetch() -> JsonValue:
        answer = model.generate(system, user, json_schema)
        try:
            parsed = parse(answer)
        except ValueError as error:  # a ValidationError is a ValueError
            answer = model.generate(system, _retry_text(user, answer, error), json_schema)
            try:
                parsed = parse(answer)
            except ValueError as second:
                errors = (
                    f" ({second.error_count()} errors)"
                    if isinstance(second, ValidationError)
                    else ""
                )
                raise LlmValidationError(
                    f"{prompt}: the model's answer failed validation twice{errors}"
                ) from None
        return cast(JsonValue, parsed.model_dump(mode="json"))

    request: dict[str, JsonValue] = {
        "model": model.model_id,
        "prompt": prompt,
        "system": system,
        "user": user,
        "schema": json_schema,
    }
    result = schema.model_validate(cached("llm", request, fetch, refresh=refresh))
    if check is not None and not refresh:
        try:
            check(result)
        except ValueError:  # cached before `check` existed or changed: ask again, replace it
            result = schema.model_validate(cached("llm", request, fetch, refresh=True))
    return result
