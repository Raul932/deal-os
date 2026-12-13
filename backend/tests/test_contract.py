"""Every row of the API contract: one case per operation (SSE cases live in test_sse.py)."""

from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from app.config import MOCKS_DIR
from app.main import app
from app.models.schemas import Organization
from tests.registry import FIXTURES
from tests.test_sse import PARSED_BRIEF


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    template: str
    status: int
    fixture: str | None
    json: Any = None
    data: dict[str, str] | None = None
    files: dict[str, tuple[str, bytes, str]] | None = None
    params: dict[str, str] | None = None
    kwargs: dict[str, Any] = field(init=False)

    def __post_init__(self) -> None:
        extra = {"json": self.json, "data": self.data, "files": self.files, "params": self.params}
        object.__setattr__(self, "kwargs", {k: v for k, v in extra.items() if v is not None})


CSV = {"file": ("x.csv", b"name\nA\n", "text/csv")}
PRODUCTION_FORM = {
    "title": "Weekend la mare",
    "type": "film",
    "budget_eur": "250000",
    "cast": '[{"creator_id": 1, "character": "ANDA"}]',
}
# Real routes: their behaviour is tested in test_creators_api.py, test_briefs_api.py,
# test_offers.py, test_briefs_run.py, test_entities_api.py, test_sponsors_api.py and
# test_radar_api.py, test_productions_api.py, test_production_analyze.py,
# test_slots_api.py, test_vault_api.py, test_pitches_api.py and test_watchlist_api.py.
# They still need the org.
REAL_CASES: list[Case] = [
    # The brief form's Category select: tested in test_categories_api.py.
    Case("GET", "/api/categories", "/api/categories", 200, None),
    Case("GET", "/api/creators", "/api/creators", 200, None),
    Case("GET", "/api/creators/1", "/api/creators/{creator_id}", 200, None),
    # Adding a creator: tested in test_creators_api.py. A name alone has no handle → 422.
    Case("POST", "/api/creators", "/api/creators", 422, None, json={"name": "New One"}),
    Case("POST", "/api/creators/import", "/api/creators/import", 200, None, files=CSV),
    # 404 on the empty test database.
    Case("POST", "/api/creators/1/reindex", "/api/creators/{creator_id}/reindex", 404, None),
    # Watchlist: tested in test_watchlist_api.py. No candidate on the empty test database.
    Case("POST", "/api/watchlist/discover", "/api/watchlist/discover", 200, None),
    Case("GET", "/api/watchlist/candidates", "/api/watchlist/candidates", 200, None),
    Case(
        "POST",
        "/api/watchlist/candidates/1/watch",
        "/api/watchlist/candidates/{candidate_id}/watch",
        404,
        None,
    ),
    Case(
        "POST",
        "/api/watchlist/candidates/1/dismiss",
        "/api/watchlist/candidates/{candidate_id}/dismiss",
        404,
        None,
    ),
    # Premium terms: tested in test_creators_api.py. Creator 1 is not in the org → 404.
    Case(
        "PATCH",
        "/api/creators/1",
        "/api/creators/{creator_id}",
        404,
        None,
        json={"is_premium": False},
    ),
    Case(
        "POST",
        "/api/creators/1/pricing/preview",
        "/api/creators/{creator_id}/pricing/preview",
        404,
        None,
        json={"is_premium": False},
    ),
    Case(
        "POST",
        "/api/briefs/parse",
        "/api/briefs/parse",
        200,
        None,
        data={"text": "Buget: 40.000 EUR"},
    ),
    # 404 on the empty test database: saved offers are tested in test_offers.py.
    Case("GET", "/api/offers/1", "/api/offers/{offer_id}", 404, None),
    # The contract draft (#131): tested in test_contract_draft.py.
    Case("GET", "/api/offers/1/contract", "/api/offers/{offer_id}/contract", 404, None),
    Case("GET", "/api/offers", "/api/offers", 200, None),
    Case("PATCH", "/api/offers/1", "/api/offers/{offer_id}", 404, None, json={"status": "sent"}),
    # SSE: the run's events are tested in test_briefs_run.py.
    Case("POST", "/api/briefs/run", "/api/briefs/run", 200, None, json={"brief": PARSED_BRIEF}),
    # SSE, 404 on the empty test database: the build is tested in test_radar_api.py.
    Case(
        "POST",
        "/api/radar/opportunities/1/build",
        "/api/radar/opportunities/{opportunity_id}/build",
        404,
        None,
    ),
    # Setup routes: tested in test_entities_api.py and test_sponsors_api.py.
    Case("GET", "/api/orgs/1", "/api/orgs/{org_id}", 200, None),
    Case("GET", "/api/entities", "/api/entities", 200, None),
    Case(
        "POST",
        "/api/entities",
        "/api/entities",
        201,
        None,
        json={"name": "Vidra Productions", "kind": "production_company"},
    ),
    Case("DELETE", "/api/entities/1", "/api/entities/{entity_id}", 404, None),
    Case("GET", "/api/sponsors", "/api/sponsors", 200, None),
    # The import needs `brand` and `category`: the shared CSV has only `name` → 422.
    Case("POST", "/api/sponsors/import", "/api/sponsors/import", 422, None, files=CSV),
    Case(
        "POST",
        "/api/sponsors",
        "/api/sponsors",
        201,
        None,
        json={"brand": "Pepsi", "category": "soft_drinks"},
    ),
    Case(
        "PATCH",
        "/api/sponsors/1",
        "/api/sponsors/{sponsor_id}",
        404,
        None,
        json={"cooldown_days": 90},
    ),
    Case("DELETE", "/api/sponsors/1", "/api/sponsors/{sponsor_id}", 404, None),
    # Catalog suggestions (#162): tested in test_catalog_suggestions_api.py.
    Case("GET", "/api/sponsors/suggestions", "/api/sponsors/suggestions", 200, None),
    Case(
        "POST",
        "/api/sponsors/suggestions/999/approve",
        "/api/sponsors/suggestions/{suggestion_id}/approve",
        404,
        None,
        json={},
    ),
    Case(
        "POST",
        "/api/sponsors/suggestions/999/dismiss",
        "/api/sponsors/suggestions/{suggestion_id}/dismiss",
        404,
        None,
    ),
    # The organization's pricing rules: tested in test_pricing_rules_api.py.
    Case("GET", "/api/pricing-rules", "/api/pricing-rules", 200, None),
    Case(
        "PUT",
        "/api/pricing-rules",
        "/api/pricing-rules",
        200,
        None,
        json={"other_factor": 1, "partner_factor": 0.9, "category_factors": {"betting": 2}},
    ),
    # The upload saves the production: tested in test_productions_api.py. Creator 1 is not in
    # the empty test database → 422.
    Case(
        "POST",
        "/api/productions",
        "/api/productions",
        422,
        None,
        data=PRODUCTION_FORM,
        files={"file": ("a.txt", b"1. INT. ROOM - DAY\nHello.", "text/plain")},
    ),
    # Reading and analyzing a production: tested in test_production_analyze.py. 404 on the
    # empty test database (the analysis answers 404 before its stream starts).
    Case("GET", "/api/productions/1", "/api/productions/{production_id}", 404, None),
    Case("GET", "/api/productions", "/api/productions", 200, None),
    Case(
        "PATCH",
        "/api/productions/1",
        "/api/productions/{production_id}",
        404,
        None,
        json={"title": "New title"},
    ),
    Case("DELETE", "/api/productions/1", "/api/productions/{production_id}", 404, None),
    Case(
        "POST",
        "/api/productions/1/analyze",
        "/api/productions/{production_id}/analyze",
        404,
        None,
    ),
    # Slot review and publishing: tested in test_slots_api.py. 404 on the empty database.
    Case(
        "POST",
        "/api/productions/1/publish",
        "/api/productions/{production_id}/publish",
        404,
        None,
    ),
    Case("PATCH", "/api/slots/1", "/api/slots/{slot_id}", 404, None, json={"status": "approved"}),
    # Previews: tested with a fake image model in test_previews.py.
    Case(
        "POST",
        "/api/slots/1/preview",
        "/api/slots/{slot_id}/preview",
        404,
        None,
        json={"brand": "Pepsi", "variant": "hero"},
    ),
    # Product images for previews: tested in test_packshots.py. A file that is not an image → 422.
    Case(
        "POST",
        "/api/packshots",
        "/api/packshots",
        422,
        None,
        data={"brand": "Pepsi"},
        files={"file": ("p.png", b"not an image", "image/png")},
    ),
    Case(
        "GET",
        "/api/packshots/check",
        "/api/packshots/check",
        200,
        None,
        params={"brand": "Pepsi"},
    ),
    # The Vault: tested in test_vault_api.py. Empty on the empty database.
    Case("GET", "/api/vault", "/api/vault", 200, None, params={"category": "soft_drinks"}),
    # The Vault overview, price change and release: tested in test_vault_overview.py.
    Case("GET", "/api/vault/overview", "/api/vault/overview", 200, None),
    Case(
        "PATCH",
        "/api/vault/slots/1",
        "/api/vault/slots/{slot_id}",
        404,
        None,
        json={"value_eur": 100},
    ),
    Case(
        "POST",
        "/api/vault/slots/1/release",
        "/api/vault/slots/{slot_id}/release",
        404,
        None,
        json={"offer_id": 1},
    ),
    # Own assets (events and catalog tracks): tested in test_own_assets_api.py.
    Case("GET", "/api/own-assets/track-candidates", "/api/own-assets/track-candidates", 200, None),
    Case(
        "POST",
        "/api/own-assets",
        "/api/own-assets",
        201,
        None,
        json={"kind": "owned_event", "name": "Beach, Please!", "price_eur": 25000},
    ),
    Case(
        "PATCH",
        "/api/own-assets/1",
        "/api/own-assets/{asset_id}",
        404,
        None,
        json={"name": "New name"},
    ),
    Case("DELETE", "/api/own-assets/1", "/api/own-assets/{asset_id}", 404, None),
    # Reading a track calls the LLM: tested with a fake in test_track_themes.py.
    Case("POST", "/api/own-assets/1/read", "/api/own-assets/{asset_id}/read", 404, None),
    # The suggestion calls the LLM: tested with a fake in test_sponsors_api.py.
    Case("POST", "/api/sponsors/suggest", "/api/sponsors/suggest", 422, None, json={"brand": " "}),
    # Market Radar: an empty database scans to zero counts and an empty feed.
    Case("POST", "/api/radar/scan", "/api/radar/scan", 200, None),
    Case("GET", "/api/radar/campaigns", "/api/radar/campaigns", 200, None),
    Case("GET", "/api/radar/opportunities", "/api/radar/opportunities", 200, None),
    # Unconfirmed leads and the contact status: tested in test_radar_leads.py and
    # test_brand_contacts_api.py.
    Case("GET", "/api/radar/leads", "/api/radar/leads", 200, None),
    # Confirm and dismiss (#161): item 999 is not in the empty test database → 404.
    Case(
        "POST",
        "/api/radar/leads/confirm",
        "/api/radar/leads/confirm",
        404,
        None,
        json={"content_item_ids": [999], "note": None},
    ),
    Case(
        "POST",
        "/api/radar/leads/dismiss",
        "/api/radar/leads/dismiss",
        404,
        None,
        json={"content_item_ids": [999]},
    ),
    Case(
        "PATCH",
        "/api/brand-contacts/999",
        "/api/brand-contacts/{contact_id}",
        404,
        None,
        json={"status": "verified"},
    ),
    # The outreach log (#160): tested in test_brand_outreach.py. Contact 999 is not the
    # org's → 404; no row for the brand → null.
    Case(
        "POST",
        "/api/brand-outreach",
        "/api/brand-outreach",
        404,
        None,
        json={"brand": "Lidl", "action": "copy_email", "contact_id": 999},
    ),
    Case(
        "GET",
        "/api/brand-outreach/latest",
        "/api/brand-outreach/latest",
        200,
        None,
        params={"brand": "Lidl"},
    ),
    # Cooldowns: tested in test_cooldowns.py and test_radar_api.py; empty database → [].
    Case("GET", "/api/radar/cooldowns", "/api/radar/cooldowns", 200, None),
    # Ads this week: tested in test_ad_wall.py; empty database → [].
    Case("GET", "/api/radar/ads-this-week", "/api/radar/ads-this-week", 200, None),
    # Future Stars: tested in test_future_stars.py and test_radar_api.py; an empty database
    # has no outside creators, so the run makes no LLM call and both answer empty lists.
    Case("GET", "/api/radar/future-stars", "/api/radar/future-stars", 200, None),
    Case("POST", "/api/radar/future-stars/run", "/api/radar/future-stars/run", 200, None),
    # Future Stars discovery: tested in test_prospects.py and test_radar_api.py. Without keys
    # the run only adds notes; prospect 999 is not in the empty test database → 404.
    Case("POST", "/api/radar/future-stars/discover", "/api/radar/future-stars/discover", 200, None),
    Case(
        "GET", "/api/radar/future-stars/prospects", "/api/radar/future-stars/prospects", 200, None
    ),
    Case(
        "POST",
        "/api/radar/future-stars/prospects/999/shortlist",
        "/api/radar/future-stars/prospects/{prospect_id}/shortlist",
        404,
        None,
        json={},
    ),
    Case(
        "POST",
        "/api/radar/future-stars/prospects/999/dismiss",
        "/api/radar/future-stars/prospects/{prospect_id}/dismiss",
        404,
        None,
    ),
    # Profile checks: tested in test_prospect_checks.py and test_radar_api.py. The empty test
    # database gives an empty queue, and an empty folder imports nothing.
    Case(
        "POST",
        "/api/radar/future-stars/checks/queue",
        "/api/radar/future-stars/checks/queue",
        200,
        None,
    ),
    Case(
        "POST",
        "/api/radar/future-stars/checks/import",
        "/api/radar/future-stars/checks/import",
        200,
        None,
    ),
    # Pitches: tested in test_pitches_api.py. Offer 1 is not in the empty test database → 404.
    Case("POST", "/api/pitches", "/api/pitches", 404, None, json={"offer_id": 1}),
    # The proof run (#131): tested in test_proof_api.py. Offer 1 is not in the empty test
    # database → 404; the stub that answered with the mock is gone.
    Case(
        "POST",
        "/api/proof",
        "/api/proof",
        404,
        None,
        json={"offer_id": 1, "creator_id": 2, "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    ),
    # SSE: the Live URL Analyzer's run is tested in test_analyze_url_api.py.
    Case(
        "POST",
        "/api/analyze-url",
        "/api/analyze-url",
        200,
        None,
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    ),
    # #199: turning an analysis into opportunities is tested in test_analyze_url_api.py and
    # test_analyzer_opportunities.py.
    Case(
        "POST",
        "/api/analyze-url/1/opportunities",
        "/api/analyze-url/{analysis_id}/opportunities",
        404,
        None,
    ),
]


def case_id(case: Case) -> str:
    return f"{case.method} {case.template}"


def fixture_as_json(name: str) -> Any:
    """The fixture re-serialised through its model, as the API would send it."""
    model, is_list = FIXTURES[name]
    adapter: TypeAdapter[Any] = TypeAdapter(list[model] if is_list else model)  # pyright: ignore[reportInvalidTypeForm]
    return adapter.dump_python(
        adapter.validate_json((MOCKS_DIR / f"{name}.json").read_bytes()), mode="json"
    )


@pytest.mark.parametrize("case", REAL_CASES, ids=case_id)
def test_scoped_route_rejects_missing_and_unknown_org(
    client: TestClient, org: Organization, case: Case
) -> None:  # AC 9
    assert client.request(case.method, case.path, **case.kwargs).status_code == 400
    unknown = {"X-Org-Id": "9999"}
    assert client.request(case.method, case.path, headers=unknown, **case.kwargs).status_code == 404


def test_parse_brief_needs_text_or_file(client: TestClient, org_headers: dict[str, str]) -> None:
    r = client.post("/api/briefs/parse", headers=org_headers)
    assert r.status_code == 400 and r.json()["detail"] == "Send text or a file"


UNSCOPED = {
    ("GET", "/api/orgs"),
    ("POST", "/api/orgs"),
    ("GET", "/api/connect/youtube/start"),
    ("GET", "/api/connect/youtube/callback"),
    ("GET", "/api/share/{token}"),  # public: the token is the key (test_share_api.py)
    ("POST", "/api/share/{token}/answer"),  # public too: the client answers (test_share_api.py)
}


def declared_operations() -> set[tuple[str, str]]:
    """Every operation under /api, read from the OpenAPI document: FastAPI 0.168 keeps
    included routers nested, so `app.routes` does not list their routes flat."""
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    return {
        (method.upper(), path)
        for path, operations in paths.items()
        if path.startswith("/api")
        for method in operations
    }


def test_the_contract_has_83_operations_and_each_one_has_a_test() -> None:  # AC 1
    covered = {(c.method, c.template) for c in REAL_CASES} | UNSCOPED
    assert declared_operations() == covered and len(covered) == 83


def test_operation_ids_are_unique_function_names() -> None:  # Decision 9
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    ids = [op["operationId"] for path in paths.values() for op in path.values()]
    assert len(ids) == len(set(ids))
    assert {"get_offer", "run_brief", "list_organizations"} <= set(ids)


# Fixtures of files the app reads, not of responses it sends.
IMPORT_SHAPES = {"ChromeDiscoveryRow", "ProductionAnalyzeEvent"}


def test_every_response_model_is_in_the_openapi_document() -> None:  # AC 11
    names = set(app.openapi()["components"]["schemas"])
    assert {model.__name__ for model, _ in FIXTURES.values()} - IMPORT_SHAPES <= names
