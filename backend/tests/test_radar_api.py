import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.models.schemas import Organization
from app.services.llm import ModelClient
from app.services.orgs import create_org
from tests.test_llm import FakeClient
from tests.test_radar import TODAY, creator, paid
from tests.test_radar_graph import ANSWER, NoKey, seed_wolt_campaign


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
    assert scan.json() == {"exposures_scanned": 2, "campaigns": 1, "opportunities": 2}
    [found] = client.get("/api/radar/campaigns", headers=org_headers).json()
    assert found["brand"] == "Wolt" and found["est_spend_is_estimate"] is True
    assert len(found["evidence"]) == 2
    opps = client.get("/api/radar/opportunities", headers=org_headers).json()
    scores = [o["score"] for o in opps]
    assert len(opps) == 2 and scores == sorted(scores, reverse=True)
    assert all(o["campaign_id"] == found["id"] for o in opps)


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
    ],
)
def test_radar_routes_require_org_header(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 400


def test_cooldowns_route_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    paid(conn, creator(conn, org, "Ana", 100_000), 40, 1000)
    [found] = client.get("/api/radar/cooldowns", headers=org_headers).json()
    assert (found["creator_name"], found["brand"], found["days_left"]) == ("Ana", "Wolt", 20)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.get("/api/radar/cooldowns", headers=other).json() == []
