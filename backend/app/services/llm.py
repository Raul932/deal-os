"""Every LLM call in the app goes through `call_llm`: render the prompt, ask the model for JSON
that matches a Pydantic schema, validate it, retry once with the validation error, and cache
only a validated answer. The API key is added at send time, so it never reaches the cache key,
a cache file or an error message."""

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar, cast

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
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"
CLAUDE_TIMEOUT_S = 50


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


def claude_schema(schema: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """A copy of a Pydantic JSON schema that Claude's structured output accepts: every object
    closed with `additionalProperties: false`, numeric and length limits dropped, and
    `minItems` kept only when it is 0 or 1."""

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
    """The strong tier: Claude through the Anthropic SDK, with structured JSON output and the
    server-side refusal fallback. Credentials come from `ANTHROPIC_API_KEY` (or an
    `ant auth login` profile); error messages carry the status only, never a key."""

    def __init__(self, model_id: str, sdk: anthropic.Anthropic | None = None) -> None:
        self._model = model_id
        self._sdk = sdk

    @property
    def model_id(self) -> str:
        return self._model

    def _client(self) -> anthropic.Anthropic:
        if self._sdk is None:
            self._sdk = anthropic.Anthropic(timeout=CLAUDE_TIMEOUT_S, max_retries=1)
        return self._sdk

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        try:
            output_config = cast(
                BetaOutputConfigParam,
                {
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": claude_schema(schema)},
                },
            )
            response: Any = self._client().beta.messages.create(
                model=self._model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config=output_config,
                betas=[CLAUDE_FALLBACK_BETA],
                fallbacks="default",
            )
        except TypeError as error:  # the SDK found no credentials at all
            if "authentication" in str(error):
                raise LlmConfigError("ANTHROPIC_API_KEY is not set") from None
            raise
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            raise LlmConfigError(f"Claude rejected the credentials ({error.status_code})") from None
        except anthropic.RateLimitError:
            raise LlmError("Claude rate limit: try again in a minute") from None
        except anthropic.APIStatusError as error:
            raise LlmError(f"Claude returned {error.status_code}") from None
        except anthropic.APIConnectionError as error:
            raise LlmError(f"Claude request failed: {type(error).__name__}") from None
        if response.stop_reason == "refusal":
            raise LlmError("Claude declined the request")
        text = next((b.text for b in response.content if b.type == "text" and b.text), "")
        if not text:
            raise LlmError(f"Claude returned no answer ({response.stop_reason})")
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


def _retry_text(user: str, answer: str, error: ValidationError) -> str:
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
) -> M:
    """Asks the model for a `schema` instance. One retry on a validation failure; only a valid
    answer is cached. `DEMO_MODE=1` with a cache miss raises `CacheMissError`."""
    model = client or client_for(tier)
    system = load_prompt(prompt, **dict(variables or {}))
    json_schema = cast(dict[str, JsonValue], schema.model_json_schema())

    def fetch() -> JsonValue:
        answer = model.generate(system, user, json_schema)
        try:
            parsed = schema.model_validate_json(answer)
        except ValidationError as error:
            answer = model.generate(system, _retry_text(user, answer, error), json_schema)
            try:
                parsed = schema.model_validate_json(answer)
            except ValidationError as second:
                raise LlmValidationError(
                    f"{prompt}: the model's answer failed validation twice "
                    f"({second.error_count()} errors)"
                ) from None
        return cast(JsonValue, parsed.model_dump(mode="json"))

    request: dict[str, JsonValue] = {
        "model": model.model_id,
        "prompt": prompt,
        "system": system,
        "user": user,
        "schema": json_schema,
    }
    return schema.model_validate(cached("llm", request, fetch, refresh=refresh))
