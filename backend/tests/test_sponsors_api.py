import json
from collections.abc import Mapping

from fastapi.testclient import TestClient

from app.services.cache import JsonValue
from app.services.llm import LlmConfigError, LlmError, ModelClient
from tests.test_briefs_api import FakeClient

BRAUN: dict[str, JsonValue] = {
    "category": "beauty",
    "competitors": ["Philips", "Braun", "Remington"],
    "adjacent_categories": ["beauty", "ecommerce", "toys"],
    "cooldown_days": 60,
    "name_variants": ["braun", "Braun Romania"],
}


class ScriptedClient:
    """Answers in turn from `answers` (the last one repeats) and records each user text."""

    def __init__(self, *answers: Mapping[str, JsonValue] | LlmError) -> None:
        self.answers = list(answers)
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        answer = self.answers[min(len(self.users), len(self.answers)) - 1]
        if isinstance(answer, LlmError):
            raise answer
        return json.dumps(answer)


def suggest(client: TestClient, headers: dict[str, str], brand: str):  # noqa: ANN201
    return client.post("/api/sponsors/suggest", headers=headers, json={"brand": brand})


def test_suggest_returns_a_cleaned_expansion(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    use_llm.append(ScriptedClient(BRAUN))
    r = suggest(client, org_headers, "Braun")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["category"] == "beauty"
    assert body["competitors"] == ["Philips", "Remington"]
    assert body["adjacent_categories"] == ["ecommerce"]
    assert body["cooldown_days"] == 60
    assert body["name_variants"] == ["Braun", "Braun Romania"]


def test_suggest_retries_an_unlisted_category_then_502s(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    fake = ScriptedClient(BRAUN | {"category": "furniture"})
    use_llm.append(fake)
    r = suggest(client, org_headers, "IKEA")
    assert r.status_code == 502
    assert "failed validation twice" in r.json()["detail"]
    assert len(fake.users) == 2
    assert "failed validation" in fake.users[1]


def test_suggest_blank_brand_is_422_without_llm(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    fake = ScriptedClient(BRAUN)
    use_llm.append(fake)
    r = suggest(client, org_headers, "  ")
    assert r.status_code == 422
    assert r.json()["detail"] == "Type a brand name"
    assert fake.users == []


def test_suggest_llm_errors_map(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    use_llm.append(FakeClient(error=LlmConfigError("GEMINI_API_KEY is not set")))
    r = suggest(client, org_headers, "Braun")
    assert (r.status_code, r.json()["detail"]) == (503, "GEMINI_API_KEY is not set")
    use_llm.append(FakeClient(error=LlmError("Gemini rate limit: try again in a minute")))
    r = suggest(client, org_headers, "Braun")
    assert (r.status_code, r.json()["detail"]) == (502, "Gemini rate limit: try again in a minute")
