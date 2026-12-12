import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.deps import fast_llm
from app.config import MOCKS_DIR
from app.main import app
from app.models.schemas import Organization, SponsorCreate
from app.services.cache import CacheMissError, JsonValue
from app.services.llm import LlmConfigError, LlmError, ModelClient
from app.services.orgs import add_sponsor

FIXTURE = (MOCKS_DIR / "parsed_brief.json").read_text(encoding="utf-8")
TEXT = {"text": "Buget: 40.000 EUR. Public: 16–24, România."}


class FakeClient:
    def __init__(self, answer: str = FIXTURE, error: LlmError | None = None) -> None:
        self.answer = answer
        self.error = error

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if self.error is not None:
            raise self.error
        return self.answer


@pytest.fixture
def use_llm() -> Iterator[list[ModelClient]]:
    """Set `use_llm.append(fake)`; the route gets the last one."""
    clients: list[ModelClient] = []
    app.dependency_overrides[fast_llm] = lambda: clients[-1]
    yield clients
    app.dependency_overrides.pop(fast_llm, None)


def test_parse_returns_the_parsed_brief(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    use_llm.append(FakeClient())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brand"] == "Pepsi"
    assert body["category"] == "soft_drinks"
    assert body["budget_eur"] == 40000
    assert body["target_countries"] == ["RO"]


def test_parse_file_without_text_is_400(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    files = {"file": ("brief.pdf", b"%PDF-1.4", "application/pdf")}
    r = client.post("/api/briefs/parse", headers=org_headers, files=files)
    assert r.status_code == 400
    assert r.json()["detail"] == "Paste the brief text: PDF upload comes in #18"


def test_parse_llm_error_is_502(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient(error=LlmError("Gemini rate limit: try again in a minute")))
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 502
    assert r.json()["detail"] == "Gemini rate limit: try again in a minute"


def test_parse_missing_key_is_503(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient(error=LlmConfigError("GEMINI_API_KEY is not set")))
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 503
    assert r.json()["detail"] == "GEMINI_API_KEY is not set"


def test_parse_is_org_scoped_catalog(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 200
    assert r.json()["category"] is None


def test_parse_demo_mode_cache_miss_is_503(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    class Missing(FakeClient):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            raise CacheMissError("llm: not cached and DEMO_MODE is on")

    use_llm.append(Missing())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 503
    assert "demo mode" in r.json()["detail"]
