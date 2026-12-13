import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.api.deps import index_deps
from app.config import MOCKS_DIR
from app.graphs.radar import COUNTER_STEPS
from app.main import app
from app.models.schemas import Offer, OfferTier, Organization
from app.services.indexing import IndexDeps
from app.services.llm import ModelClient
from app.services.orgs import create_org
from app.services.prospects import record_prospect
from app.services.youtube import YouTubeClient
from tests.test_future_stars import RISING, add_series, flags, outside
from tests.test_inbound import Unreachable, add_post
from tests.test_llm import FakeClient
from tests.test_prospects import DAY as PROSPECT_DAY
from tests.test_prospects import Network
from tests.test_prospects import found as prospect_found
from tests.test_radar import TODAY, creator, paid
from tests.test_radar_graph import ANSWER, NoKey, seed_wolt_campaign
from tests.test_sse import read_events

TODAY_NOON = datetime(2026, 12, 11, 12, 0)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)


def test_scan_then_feed(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    use_llm.append(FakeClient([ANSWER]))
    scan = client.post("/api/radar/scan", headers=org_headers)
    assert scan.status_code == 200
    assert scan.json() == {"exposures_scanned": 2, "campaigns": 1, "opportunities": 3}
    [found] = client.get("/api/radar/campaigns", headers=org_headers).json()
    assert found["brand"] == "Wolt" and found["est_spend_is_estimate"] is True
    assert len(found["evidence"]) == 2
    opps = client.get("/api/radar/opportunities", headers=org_headers).json()
    scores = [o["score"] for o in opps]
    assert len(opps) == 3 and scores == sorted(scores, reverse=True)
    assert all(o["campaign_id"] == found["id"] for o in opps)
    assert all(len(o["score_parts"]) == 6 and "budget_is_floor" in o for o in opps)  # #158
    assert found["spend_is_floor"] is False


def test_feed_is_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    use_llm.append(FakeClient([ANSWER]))
    client.post("/api/radar/scan", headers=org_headers)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.get("/api/radar/campaigns", headers=other).json() == []
    assert client.get("/api/radar/opportunities", headers=other).json() == []


def test_scan_without_key_is_503(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    use_llm.append(NoKey())
    assert client.post("/api/radar/scan", headers=org_headers).status_code == 503


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/radar/scan"),
        ("get", "/api/radar/campaigns"),
        ("get", "/api/radar/opportunities"),
        ("get", "/api/radar/cooldowns"),
        ("get", "/api/radar/ads-this-week"),
        ("get", "/api/radar/future-stars"),
        ("post", "/api/radar/future-stars/run"),
        ("post", "/api/radar/opportunities/1/build"),
        ("post", "/api/radar/leads/confirm"),
        ("post", "/api/radar/leads/dismiss"),
    ],
)
def test_radar_routes_require_org_header(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 400


# --- Counter-campaign build (#34) -------------------------------------------------------


def scanned_glovo(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> dict[str, Any]:
    """Scans with the fake LLM and returns the Glovo opportunity. Later LLM calls fail."""
    use_llm.append(FakeClient([ANSWER]))
    assert client.post("/api/radar/scan", headers=org_headers).status_code == 200
    use_llm.append(Unreachable())
    opps = client.get("/api/radar/opportunities", headers=org_headers).json()
    [glovo] = [o for o in opps if o["brand"] == "Glovo"]
    return glovo


def build(client: TestClient, headers: dict[str, str], opportunity_id: int) -> Any:
    return client.stream(
        "POST", f"/api/radar/opportunities/{opportunity_id}/build", headers=headers
    )


def test_build_streams_and_saves_a_radar_offer(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    cara = creator(conn, org, "Cara", 50_000)
    conn.execute("UPDATE creators SET comments_to_views = 0.01 WHERE org_id = ?", (org.id,))
    for cid in (cara,):
        add_post(conn, cid, TODAY_NOON)
    conn.commit()
    glovo = scanned_glovo(client, org_headers, use_llm)

    with build(client, org_headers, glovo["id"]) as r:
        assert r.status_code == 200
        events = read_events(r)

    for name in COUNTER_STEPS:
        assert [e["status"] for e in events if e["step"] == name] == ["running", "done"], name
    assert len(events) == 2 * len(COUNTER_STEPS)
    assert events[0]["step"] == "build_synthetic_brief"
    first_done = events[1]
    assert first_done["detail"] == (
        "Glovo vs Wolt · budget €5,000.00"
        " (high-tier floor; estimated rival spend €2,600.00 is below it)"
        " · target 18-24, 25-34, RO from the food delivery default · 2 rival creators blocked"
    )
    last = events[-1]
    assert (last["step"], last["status"]) == ("save_offer", "done")
    assert isinstance(last["result_id"], int)
    assert all(e["result_id"] is None for e in events[:-1])

    r = client.get(f"/api/offers/{last['result_id']}", headers=org_headers)
    assert r.status_code == 200
    offer = Offer.model_validate(r.json())
    [campaign] = client.get("/api/radar/campaigns", headers=org_headers).json()
    assert (offer.source, offer.source_campaign_id) == ("radar", campaign["id"])
    assert offer.brand == "Glovo" and offer.parsed_brief.budget_eur == 5000
    assert "Wolt" in offer.competitors
    tier1 = {c.name for c in offer.tier1.creators}
    assert "Cara" in tier1 and not tier1 & {"Ana", "Bogdan"}
    blocked = {c.name: c for c in offer.excluded if c.name in {"Ana", "Bogdan"}}
    assert set(blocked) == {"Ana", "Bogdan"}
    for c in blocked.values():
        assert c.severity == "hard_block" and not c.included
        assert c.findings[0].reason.startswith("Ran Wolt's paid campaign")
        assert c.findings[0].exposure is not None
        assert c.findings[0].exposure.brand == "Wolt"
    OfferTier.model_validate(offer.tier2.model_dump())


def test_build_step_names_match_the_contract_mock() -> None:
    mock = json.loads((MOCKS_DIR / "events_radar_build.json").read_text(encoding="utf-8"))
    mocked = list(dict.fromkeys(e["step"] for e in mock))
    assert mocked == list(COUNTER_STEPS)


def test_build_unknown_opportunity_is_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    assert client.post("/api/radar/opportunities/999/build", headers=org_headers).status_code == 404


def test_build_other_orgs_opportunity_is_404(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    glovo = scanned_glovo(client, org_headers, use_llm)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    r = client.post(f"/api/radar/opportunities/{glovo['id']}/build", headers=other)
    assert r.status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_build_hidden_campaign_is_404(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    glovo = scanned_glovo(client, org_headers, use_llm)
    conn.execute("UPDATE campaigns SET is_current = 0 WHERE org_id = ?", (org.id,))
    conn.commit()
    r = client.post(f"/api/radar/opportunities/{glovo['id']}/build", headers=org_headers)
    assert r.status_code == 404


def test_build_twice_returns_the_same_offer(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    glovo = scanned_glovo(client, org_headers, use_llm)
    results: list[int] = []
    for _ in range(2):
        with build(client, org_headers, glovo["id"]) as r:
            events = read_events(r)
        assert events[-1]["step"] == "save_offer" and events[-1]["status"] == "done"
        results.append(events[-1]["result_id"])
    assert results[0] == results[1]
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 1


def test_cooldowns_route_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    ana = creator(conn, org, "Ana", 100_000)
    conn.execute("UPDATE creators SET is_roster = 1 WHERE id = ?", (ana,))  # cooldowns: roster
    paid(conn, ana, 40, 1000)
    [found] = client.get("/api/radar/cooldowns", headers=org_headers).json()
    assert (found["creator_name"], found["brand"], found["days_left"]) == ("Ana", "Wolt", 20)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.get("/api/radar/cooldowns", headers=other).json() == []


# --- Future Stars (#96) -----------------------------------------------------------------


def test_future_stars_before_run_is_empty(client: TestClient, org_headers: dict[str, str]) -> None:
    r = client.get("/api/radar/future-stars", headers=org_headers)
    assert r.status_code == 200
    assert r.json() == {
        "ran_at": None,
        "recommended": [],
        "not_recommended": [],
        "not_enough_data": [],
    }


def seed_rising_star(conn: sqlite3.Connection, org: Organization) -> int:
    c = outside(conn, org, "Ana")
    add_series(conn, c, RISING)
    conn.execute("UPDATE content_items SET caption = 'Vlog de weekend' WHERE creator_id = ?", (c,))
    conn.commit()
    return c


def test_run_then_get(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_rising_star(conn, org)
    use_llm.append(FakeClient([flags()]))
    run = client.post("/api/radar/future-stars/run", headers=org_headers)
    assert run.status_code == 200
    [star] = run.json()["recommended"]
    assert (star["creator"]["name"], star["rating"], star["momentum"]["growth_pct"]) == (
        "Ana",
        "yes",
        100.0,
    )
    assert client.get("/api/radar/future-stars", headers=org_headers).json() == run.json()


def test_future_stars_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_rising_star(conn, org)
    use_llm.append(FakeClient([flags()]))
    client.post("/api/radar/future-stars/run", headers=org_headers)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.get("/api/radar/future-stars", headers=other).json()["recommended"] == []


def test_future_stars_run_without_key_is_503(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_rising_star(conn, org)
    use_llm.append(NoKey())
    assert client.post("/api/radar/future-stars/run", headers=org_headers).status_code == 503


def test_build_same_brand_streams_a_pitch_for_the_campaign_brand(  # #114
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    seed_wolt_campaign(conn, org)
    use_llm.append(FakeClient([ANSWER]))
    assert client.post("/api/radar/scan", headers=org_headers).status_code == 200
    use_llm.append(Unreachable())
    opps = client.get("/api/radar/opportunities", headers=org_headers).json()
    [own] = [o for o in opps if o["kind"] == "same_brand"]
    with build(client, org_headers, own["id"]) as r:
        assert r.status_code == 200
        events = read_events(r)
    assert events[1]["detail"] == (
        "Wolt's next wave · budget €5,000.00 (campaign spend est. €2,600.00)"
        " · target 18-24, 25-34, RO from the food delivery default"
    )
    last = events[-1]
    assert (last["step"], last["status"]) == ("save_offer", "done")
    offer = Offer.model_validate(
        client.get(f"/api/offers/{last['result_id']}", headers=org_headers).json()
    )
    assert (offer.brand, offer.source) == ("Wolt", "radar")
    assert not any(
        c.findings and c.findings[0].reason.startswith("Ran Wolt") for c in offer.excluded
    )


# --- Future Stars discovery ------------------------------------------------------------------


@pytest.fixture
def discovery_net(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Network]:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setattr(creators_api, "today", lambda: PROSPECT_DAY)
    net = Network()
    http = net.client()
    app.dependency_overrides[index_deps] = lambda: IndexDeps(
        YouTubeClient("KEY", http), "TOKEN", http
    )
    yield net
    app.dependency_overrides.pop(index_deps, None)


def _discover(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post("/api/radar/future-stars/discover", headers=headers)
    assert response.status_code == 200
    return response.json()


@pytest.mark.usefixtures("discovery_net")
def test_discover_route_returns_discovery(client: TestClient, org_headers: dict[str, str]) -> None:
    body = _discover(client, org_headers)
    assert body["new_prospects"] >= 1
    assert all(p["reasons"] and p["reasons"][0]["evidence_url"] for p in body["prospects"])
    listed = client.get("/api/radar/future-stars/prospects", headers=org_headers).json()
    assert [p["id"] for p in listed] == [p["id"] for p in body["prospects"]]


@pytest.mark.usefixtures("discovery_net")
def test_shortlist_route_sets_note(client: TestClient, org_headers: dict[str, str]) -> None:
    first = _discover(client, org_headers)["prospects"][0]
    response = client.post(
        f"/api/radar/future-stars/prospects/{first['id']}/shortlist",
        json={"note": "call Monday"},
        headers=org_headers,
    )
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["note"]) == ("shortlisted", "call Monday")
    shortlisted = client.get(
        "/api/radar/future-stars/prospects", params={"status": "shortlisted"}, headers=org_headers
    ).json()
    assert [p["id"] for p in shortlisted] == [first["id"]]


@pytest.mark.usefixtures("discovery_net")
def test_dismiss_route_hides_from_discovery_list(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    first = _discover(client, org_headers)["prospects"][0]
    url = f"/api/radar/future-stars/prospects/{first['id']}/dismiss"
    assert client.post(url, headers=org_headers).json()["status"] == "dismissed"
    again = _discover(client, org_headers)
    assert first["id"] not in {p["id"] for p in again["prospects"]}


def test_unknown_prospect_404(client: TestClient, org_headers: dict[str, str]) -> None:
    for action in ("shortlist", "dismiss"):
        response = client.post(
            f"/api/radar/future-stars/prospects/999/{action}", json={}, headers=org_headers
        )
        assert response.status_code == 404


def test_checks_queue_and_import_routes(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    for handle in ("@ana", "@bob"):
        record_prospect(
            conn, org.id, prospect_found(handle, url=f"https://www.tiktok.com/{handle}/video/1")
        )
    queue = client.post("/api/radar/future-stars/checks/queue", headers=org_headers)
    assert queue.status_code == 200
    body = queue.json()
    assert len(body["prospects"]) == 2
    assert body["path"] == f"imports/chrome/prospect_checks/{org.id}/queue.json"
    assert {p["handle"] for p in body["prospects"]} == {"ana", "bob"}

    imported = client.post("/api/radar/future-stars/checks/import", headers=org_headers)
    assert imported.status_code == 200
    assert imported.json() == {"loaded": 0, "skipped": 0, "warnings": []}

    for path in ("/api/radar/future-stars/checks/queue", "/api/radar/future-stars/checks/import"):
        assert client.post(path).status_code == 400
