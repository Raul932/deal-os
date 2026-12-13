"""`POST /api/briefs/run` on the inbound graph (#11, AC 1, AC 5 and AC 6)."""

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.graphs.inbound import STEPS
from app.models.schemas import Offer, Organization
from app.services.llm import ModelClient
from app.services.orgs import create_org
from tests.test_concepts import ConceptClient
from tests.test_inbound import make_premium
from tests.test_inbound_graph import (
    TODAY,
    _sponsor,  # pyright: ignore[reportPrivateUsage]
    parsed,
    priced_creator,
    seed_profiles,
    seed_run,
)
from tests.test_sponsors_api import BRAUN, ScriptedClient
from tests.test_sse import read_events


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)


def run_brief(
    client: TestClient, org_id: int, competitors: list[str] | None = None, **brief: object
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"brief": parsed(**brief).model_dump(mode="json")}
    if competitors is not None:
        body["competitors"] = competitors
    with client.stream(
        "POST", "/api/briefs/run", headers={"X-Org-Id": str(org_id)}, json=body
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return read_events(r)


def _offer(client: TestClient, org_id: int, offer_id: int) -> Offer:
    r = client.get(f"/api/offers/{offer_id}", headers={"X-Org-Id": str(org_id)})
    assert r.status_code == 200, r.text
    return Offer.model_validate(r.json())


def test_run_endpoint_streams_and_saves(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    other = create_org(conn, "Other Org")
    priced_creator(conn, other.id, "Elsewhere", 100_000, 1.0)

    events = run_brief(client, org.id, budget_eur=40000)

    assert len(events) == 2 * len(STEPS)
    assert all({"step", "status", "detail"} <= set(e) for e in events)
    last = events[-1]
    assert (last["step"], last["status"]) == ("save_offer", "done")
    assert isinstance(last["result_id"], int)
    offer = _offer(client, org.id, last["result_id"])
    [selly] = [c for c in offer.excluded if c.name == "Selly"]
    assert selly.severity == "hard_block" and not selly.included
    exposure = selly.findings[0].exposure
    assert exposure is not None and exposure.evidence_url
    assert "Selly" not in {c.name for c in offer.tier1.creators}
    assert offer.tier1.total_eur <= 40000
    assert "Elsewhere" not in offer.model_dump_json()
    assert (offer.source, offer.source_campaign_id) == ("brief", None)


def test_run_with_chips_overrides_competitors(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    events = run_brief(client, org.id, competitors=["Wolt"])
    offer = _offer(client, org.id, events[-1]["result_id"])
    assert offer.competitors == ["Wolt"]
    assert offer.excluded == []
    assert "Selly" in {c.name for c in offer.tier1.creators if c.included}


def test_offer_from_other_org_is_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    other = create_org(conn, "Other Org")
    offer_id = run_brief(client, org.id)[-1]["result_id"]
    r = client.get(f"/api/offers/{offer_id}", headers={"X-Org-Id": str(other.id)})
    assert r.status_code == 404


def test_run_with_no_indexed_creators(
    client: TestClient, conn: sqlite3.Connection, org: Organization, use_llm: list[ModelClient]
) -> None:
    use_llm.append(ScriptedClient(BRAUN | {"category": "soft_drinks"}))  # Pepsi is not saved
    events = run_brief(client, org.id)
    assert events[-1]["status"] == "done"
    offer = _offer(client, org.id, events[-1]["result_id"])
    assert offer.tier1.creators == [] and offer.tier1.total_eur == 0


def test_run_reports_a_bad_brief_as_an_error_event(client: TestClient, org: Organization) -> None:
    events = run_brief(client, org.id, budget_eur=None)
    assert events[-1] == {
        "step": "parse_brief",
        "status": "error",
        "detail": "The brief needs a budget in euros",
        "result_id": None,
    }


def test_run_endpoint_suggests_for_an_unknown_brand(
    client: TestClient, conn: sqlite3.Connection, org: Organization, use_llm: list[ModelClient]
) -> None:  # #51 AC 4
    use_llm.append(ScriptedClient(BRAUN))
    events = run_brief(client, org.id, brand="Braun", category="beauty")
    [expand] = [e for e in events if e["step"] == "expand_competitors" and e["status"] == "done"]
    assert expand["detail"].endswith(" · suggested by the model: not in the catalog")
    offer = _offer(client, org.id, events[-1]["result_id"])
    assert offer.competitors == ["Philips", "Remington"]


def test_run_endpoint_offers_concepts_from_the_strong_tier(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_strong_llm: list[ModelClient],
) -> None:  # #56
    ids = seed_run(conn, org)
    seed_profiles(conn, ids["Alpha"], ids["Bravo"])
    use_strong_llm.append(ConceptClient())
    events = run_brief(client, org.id)
    assert events[-1]["status"] == "done", events[-1]
    offer = _offer(client, org.id, events[-1]["result_id"])
    included = [c for c in offer.tier1.creators if c.included]
    assert included and all(len(c.concepts) == 3 for c in included)


def test_run_category_is_matched_ignoring_case(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:  # a "Betting" brief must still meet a premium creator's refusal of "betting"
    ids = seed_run(conn, org)
    make_premium(conn, ids["Alpha"], 15000, ["betting"])
    _sponsor(conn, org, "Betano", "betting")

    events = run_brief(
        client, org.id, brand="Betano", category="Betting", budget_eur=100000, exclusions=[]
    )

    offer = _offer(client, org.id, events[-1]["result_id"])
    assert [c.creator_id for c in offer.excluded if c.creator_id == ids["Alpha"]] == [ids["Alpha"]]
    assert ids["Alpha"] not in [c.creator_id for c in offer.tier1.creators]


def test_the_stage_changes_no_creator_score_price_or_order(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    """G4: the same brief run with each of the three stages gives equal Tier 1s; only the
    saved brief carries the stage the form sent (G1)."""
    seed_run(conn, org)
    tiers: list[dict[str, Any]] = []
    for stage in ("awareness", "consideration", "conversion"):
        events = run_brief(client, org.id, objective_stage=stage)
        assert events[-1]["status"] == "done", events[-1]
        offer = _offer(client, org.id, events[-1]["result_id"])
        assert offer.parsed_brief.objective_stage == stage
        tiers.append(
            {
                "tier1": offer.tier1.model_dump(),
                "excluded": [c.model_dump() for c in offer.excluded],
                "roles": offer.roles.model_dump(),
                "current_total": offer.current_total,
            }
        )
    assert tiers[0]["tier1"]["creators"], "the run picked nobody"
    assert tiers[0] == tiers[1] == tiers[2]


def test_run_unknown_category_is_422(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    body = {"brief": parsed(category="gambling").model_dump(mode="json")}
    r = client.post("/api/briefs/run", headers={"X-Org-Id": str(org.id)}, json=body)
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: gambling"
