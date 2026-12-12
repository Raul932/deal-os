"""Every LLM call in the app goes through `call_llm`: render the prompt, ask the model for JSON
that matches a Pydantic schema, validate it, retry once with the validation error, and cache
only a validated answer. The API key is added at send time, so it never reaches the cache key,
a cache file or an error message."""

import base64
import hashlib
import os
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol, TypeVar, cast

import httpx2
from pydantic import BaseModel, ValidationError

from app.config import load_env
from app.services.cache import JsonValue, as_dict, as_list, as_str, cached

Tier = Literal["fast", "strong"]
M = TypeVar("M", bound=BaseModel)

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_FAST_MODEL = "gemini-3.8-flash"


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


class VisionClient(Protocol):
    """A model that also reads images. Images are PNG bytes, sent before the text."""

    @property
    def model_id(self) -> str: ...

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str: ...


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
        return self._send(system, [{"text": user}], schema)

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        parts: list[JsonValue] = [
            {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(img).decode()}}
            for img in images
        ]
        parts.append({"text": user})
        return self._send(system, parts, schema)

    def _send(self, system: str, parts: list[JsonValue], schema: dict[str, JsonValue]) -> str:
        if not self._key:
            raise LlmConfigError("GEMINI_API_KEY is not set")
        body: dict[str, JsonValue] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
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


@lru_cache(maxsize=1)
def _shared_http() -> httpx2.Client:
    """One connection pool for every Gemini client in the process."""
    return httpx2.Client(timeout=60)


def client_for(tier: Tier) -> ModelClient:
    """The client for a tier. A missing key surfaces at `generate`, not here."""
    if tier == "strong":
        raise LlmError("strong tier: no client yet")
    load_env()
    model = os.environ.get("GEMINI_FAST_MODEL") or DEFAULT_FAST_MODEL
    return GeminiClient(model, os.environ.get("GEMINI_API_KEY") or None, _shared_http())


def vision_client_for(tier: Tier) -> VisionClient:
    """The vision client for a tier: only the fast tier (Gemini Flash) reads images."""
    if tier != "fast":
        raise LlmError(f"{tier} tier: no vision client")
    load_env()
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


def _validated(
    prompt: str, user: str, schema: type[M], generate: Callable[[str], str]
) -> JsonValue:
    """Asks with `user`, validates, and retries once with the validation error."""
    answer = generate(user)
    try:
        parsed = schema.model_validate_json(answer)
    except ValidationError as error:
        answer = generate(_retry_text(user, answer, error))
        try:
            parsed = schema.model_validate_json(answer)
        except ValidationError as second:
            raise LlmValidationError(
                f"{prompt}: the model's answer failed validation twice "
                f"({second.error_count()} errors)"
            ) from None
    return cast(JsonValue, parsed.model_dump(mode="json"))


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
        return _validated(
            prompt, user, schema, lambda text: model.generate(system, text, json_schema)
        )

    request: dict[str, JsonValue] = {
        "model": model.model_id,
        "prompt": prompt,
        "system": system,
        "user": user,
        "schema": json_schema,
    }
    return schema.model_validate(cached("llm", request, fetch, refresh=refresh))


def call_vision_llm(
    prompt: str,
    user: str,
    images: Sequence[bytes],
    schema: type[M],
    tier: Tier = "fast",
    *,
    client: VisionClient | None = None,
    refresh: bool = False,
) -> M:
    """`call_llm` for a prompt with images. The cache key holds each image's sha256, never its
    bytes, so a changed sheet asks again and an unchanged one never does."""
    model = client or vision_client_for(tier)
    system = load_prompt(prompt)
    json_schema = cast(dict[str, JsonValue], schema.model_json_schema())
    pictures = list(images)

    def fetch() -> JsonValue:
        return _validated(
            prompt,
            user,
            schema,
            lambda text: model.generate_vision(system, text, json_schema, pictures),
        )

    request: dict[str, JsonValue] = {
        "model": model.model_id,
        "prompt": prompt,
        "system": system,
        "user": user,
        "schema": json_schema,
        "images": [hashlib.sha256(img).hexdigest() for img in pictures],
    }
    return schema.model_validate(cached("llm", request, fetch, refresh=refresh))
