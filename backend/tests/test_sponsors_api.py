import json
import sqlite3
from collections.abc import Mapping

from fastapi.testclient import TestClient

from app.models.schemas import SponsorCreate
from app.services.cache import JsonValue
from app.services.llm import LlmConfigError, LlmError, ModelClient
from app.services.orgs import add_sponsor, create_org, list_sponsors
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


# --- The catalog -------------------------------------------------------------------------

BRAUN_SPONSOR = {
    "brand": "Braun",
    "category": "beauty",
    "competitors": ["Philips"],
    "is_ecosystem_partner": True,
    "name_variants": ["Braun"],
}


def test_sponsor_crud_stores_the_partner_flag(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    created = client.post("/api/sponsors", headers=org_headers, json=BRAUN_SPONSOR)
    assert created.status_code == 201, created.text
    sponsor = created.json()
    assert sponsor["is_ecosystem_partner"] is True
    assert sponsor["competitors"] == ["Philips"] and sponsor["cooldown_days"] == 60
    assert client.get("/api/sponsors", headers=org_headers).json() == [sponsor]
    path = f"/api/sponsors/{sponsor['id']}"
    patched = client.patch(path, headers=org_headers, json={"cooldown_days": 90})
    assert patched.status_code == 200, patched.text
    assert patched.json() == {**sponsor, "cooldown_days": 90}
    assert client.delete(path, headers=org_headers).status_code == 204
    assert client.get("/api/sponsors", headers=org_headers).json() == []


def test_sponsors_are_listed_by_brand(client: TestClient, org_headers: dict[str, str]) -> None:
    for brand in ("pepsi", "Coca-Cola", "Fanta"):
        body = {"brand": brand, "category": "soft_drinks"}
        assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    brands = [s["brand"] for s in client.get("/api/sponsors", headers=org_headers).json()]
    assert brands == ["Coca-Cola", "Fanta", "pepsi"]


def test_duplicate_brand_is_409(client: TestClient, org_headers: dict[str, str]) -> None:
    for brand in ("Pepsi", "Coca-Cola"):
        body = {"brand": brand, "category": "soft_drinks"}
        assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    dup = {"brand": "pépsi", "category": "soft_drinks"}
    r = client.post("/api/sponsors", headers=org_headers, json=dup)
    assert r.status_code == 409
    assert r.json()["detail"] == "pépsi is already in the catalog"
    cola = client.get("/api/sponsors", headers=org_headers).json()[0]
    r = client.patch(f"/api/sponsors/{cola['id']}", headers=org_headers, json={"brand": "PEPSI"})
    assert r.status_code == 409
    assert r.json()["detail"] == "PEPSI is already in the catalog"
    same = client.patch(
        f"/api/sponsors/{cola['id']}", headers=org_headers, json={"brand": "COCA-COLA"}
    )
    assert same.status_code == 200 and same.json()["brand"] == "COCA-COLA"


def test_unknown_category_is_422(client: TestClient, org_headers: dict[str, str]) -> None:
    r = client.post(
        "/api/sponsors", headers=org_headers, json={**BRAUN_SPONSOR, "category": "furniture"}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: furniture"
    sponsor = client.post("/api/sponsors", headers=org_headers, json=BRAUN_SPONSOR).json()
    r = client.patch(
        f"/api/sponsors/{sponsor['id']}",
        headers=org_headers,
        json={"adjacent_categories": ["toys"]},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: toys"


def test_patch_missing_sponsor_is_404(client: TestClient, org_headers: dict[str, str]) -> None:
    assert client.patch("/api/sponsors/99", headers=org_headers, json={}).status_code == 404
    assert client.delete("/api/sponsors/99", headers=org_headers).status_code == 404


def test_sponsors_are_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    theirs, _ = add_sponsor(conn, other.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    assert client.get("/api/sponsors", headers=org_headers).json() == []
    path = f"/api/sponsors/{theirs.id}"
    assert client.patch(path, headers=org_headers, json={"cooldown_days": 5}).status_code == 404
    assert client.delete(path, headers=org_headers).status_code == 404
    assert list_sponsors(conn, other.id) == [theirs]
