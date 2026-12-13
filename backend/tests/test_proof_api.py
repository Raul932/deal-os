"""`POST /api/proof` (#131 Part C, #41): the real proof run behind the route, with fakes."""

import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.deps import proof_deps
from app.main import app
from app.models.schemas import Organization, ProofReport
from app.services.orgs import create_org
from tests.test_contract import fixture_as_json
from tests.test_proof import YOUTUBE_URL, won_deal
from tests.test_proof import proof_deps as fake_proof_deps


@pytest.fixture
def fakes() -> Iterator[None]:
    app.dependency_overrides[proof_deps] = lambda: fake_proof_deps()
    yield
    app.dependency_overrides.pop(proof_deps, None)


def test_200_on_a_won_deal(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    fakes: None,
) -> None:
    offer_id, majii = won_deal(conn, org)
    body = {"offer_id": offer_id, "creator_id": majii, "url": YOUTUBE_URL}
    r = client.post("/api/proof", headers=org_headers, json=body)
    assert r.status_code == 200, r.text
    report = ProofReport.model_validate(r.json())
    assert (report.views, report.actual_cpm_eur, report.projected_cpm_eur) == (140_000, 25.0, 35.0)
    assert r.json() != fixture_as_json("proof_report")  # no longer the mock
    deal = client.get(f"/api/offers/{offer_id}", headers=org_headers).json()
    assert [ProofReport.model_validate(p) for p in deal["proofs"]] == [report]


def test_409_on_a_sent_deal(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    fakes: None,
) -> None:
    offer_id, majii = won_deal(conn, org, won=False)
    body = {"offer_id": offer_id, "creator_id": majii, "url": YOUTUBE_URL}
    r = client.post("/api/proof", headers=org_headers, json=body)
    assert r.status_code == 409
    assert r.json()["detail"] == "Set the deal to Won first"


def test_404_for_a_bench_creator_and_an_unknown_offer(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    fakes: None,
) -> None:
    offer_id, majii = won_deal(conn, org)
    bench = conn.execute("SELECT id FROM creators WHERE name = 'Bravo'").fetchone()[0]
    body = {"offer_id": offer_id, "creator_id": bench, "url": YOUTUBE_URL}
    assert client.post("/api/proof", headers=org_headers, json=body).status_code == 404
    unknown = {"offer_id": offer_id + 1, "creator_id": majii, "url": YOUTUBE_URL}
    assert client.post("/api/proof", headers=org_headers, json=unknown).status_code == 404


def test_422_for_an_instagram_url(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    fakes: None,
) -> None:
    offer_id, majii = won_deal(conn, org)
    body = {"offer_id": offer_id, "creator_id": majii, "url": "https://www.instagram.com/p/C1/"}
    r = client.post("/api/proof", headers=org_headers, json=body)
    assert r.status_code == 422
    assert r.json()["detail"] == "Paste a YouTube or TikTok video link"


def test_503_without_a_youtube_key(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """The autouse offline deps have no YouTube client: the rep is told the key is missing."""
    offer_id, majii = won_deal(conn, org)
    body = {"offer_id": offer_id, "creator_id": majii, "url": YOUTUBE_URL}
    r = client.post("/api/proof", headers=org_headers, json=body)
    assert r.status_code == 503
    assert r.json()["detail"] == "YOUTUBE_API_KEY is not set"


def test_another_organization_gets_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization, fakes: None
) -> None:
    offer_id, majii = won_deal(conn, org)
    other = create_org(conn, "Other Org")
    body = {"offer_id": offer_id, "creator_id": majii, "url": YOUTUBE_URL}
    r = client.post("/api/proof", headers={"X-Org-Id": str(other.id)}, json=body)
    assert r.status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM proof_reports").fetchone()[0] == 0
