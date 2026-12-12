"""The Vault loop end to end, in one app session with no restart (#25, AC-08): a script is
uploaded and analyzed, its food-delivery slot approved and published, and Brief 1 (Bolt Food)
then offers that slot in Tier 2 at its price."""

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.models.schemas import Offer, Organization, ProductionAnalysis, SponsorCreate
from app.services.llm import ModelClient
from app.services.orgs import add_sponsor
from tests.test_briefs_run import run_brief
from tests.test_inbound import Unreachable, add_post
from tests.test_inbound_graph import TODAY, _days_ago, priced_creator  # pyright: ignore[reportPrivateUsage]
from tests.test_production_analyze import UNSAFE
from tests.test_production_graph import FOOD, SCRIPT_A, BatchFake
from tests.test_rewrites import FakeClaude

# Brief 1 (scripts/briefs/brief1_bolt_food.txt) as the brief intake parses it; the run takes
# the parsed, edited brief.
BRIEF_1: dict[str, Any] = {
    "brand": "Bolt Food",
    "category": "food_delivery",
    "budget_eur": 50000,
    "target_age_bands": ["18-24", "25-34"],
    "target_countries": ["RO"],
    "objectives": ["Grow orders among 18-30 year olds in large cities"],
    "mandatory_messages": ["livrare rapidă", "reducere la prima comandă în aplicație"],
    "exclusions": ["alcohol", "gambling", "explicit language"],
}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)
    monkeypatch.setattr("app.graphs.production.RETRY_DELAY_S", 0.0)


def seed_bolt_food(conn: sqlite3.Connection, org: Organization) -> None:
    """Bolt Food in the catalog and two indexed creators with recent posts."""
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Bolt Food", category="food_delivery", competitors=["Glovo", "Wolt"]),
    )
    for name, views in (("Alpha", 100_000), ("Bravo", 50_000)):
        cid = priced_creator(conn, org.id, name, views, 10.0)
        add_post(conn, cid, _days_ago(2))
        add_post(conn, cid, _days_ago(5))
    conn.commit()


def tier2_slots(client: TestClient, org: Organization, llm: list[ModelClient]) -> dict[int, float]:
    llm.append(Unreachable())
    events = run_brief(client, org.id, **BRIEF_1)
    last = events[-1]
    assert (last["step"], last["status"]) == ("save_offer", "done"), last
    r = client.get(f"/api/offers/{last['result_id']}", headers={"X-Org-Id": str(org.id)})
    assert r.status_code == 200
    offer = Offer.model_validate(r.json())
    return {s.id: s.value_eur for s in offer.tier2.slots}


def test_published_slot_appears_in_tier2(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
    use_strong_llm: list[ModelClient],
) -> None:
    seed_bolt_food(conn, org)
    use_strong_llm.append(FakeClaude({}, failing={"Bolt Food"}))  # no rewrite: like no key

    # 1. Upload Script A: its analysis runs in the background after the response.
    use_llm.append(BatchFake([FOOD], unsafe=UNSAFE))
    r = client.post(
        "/api/productions",
        headers=org_headers,
        data={"title": "Weekend la mare", "type": "film", "budget_eur": "250000"},
        files={"file": ("script_a.txt", SCRIPT_A.encode("utf-8"), "text/plain")},
    )
    assert r.status_code == 201, r.text
    pid = r.json()["production_id"]

    # 2. Read the finished analysis.
    r = client.get(f"/api/productions/{pid}", headers=org_headers)
    result = ProductionAnalysis.model_validate(r.json())
    assert result.production.run.status == "ready", result.production.run.error
    [slot] = [s for s in result.slots if s.category == "food_delivery"]

    # 3. Approve it: approved is not yet published, so Brief 1 does not offer it.
    r = client.patch(f"/api/slots/{slot.id}", headers=org_headers, json={"status": "approved"})
    assert r.status_code == 200
    assert slot.id not in tier2_slots(client, org, use_llm)

    # 4. Publish it: the next Brief 1 run offers it in Tier 2 at its price.
    r = client.post(f"/api/productions/{pid}/publish", headers=org_headers)
    assert r.json() == {"published_slot_ids": [slot.id]}
    vault = client.get("/api/vault", headers=org_headers, params={"category": "food_delivery"})
    assert [s["id"] for s in vault.json()] == [slot.id]

    assert tier2_slots(client, org, use_llm) == {slot.id: slot.value_eur}
