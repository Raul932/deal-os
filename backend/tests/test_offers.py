"""The offer store and `GET /api/offers/{id}` (#11, AC 2 and AC 5)."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.models.db import create_tables
from app.models.schemas import (
    Exposure,
    Finding,
    Offer,
    OfferCreator,
    OfferTier,
    Organization,
    ParsedBrief,
    ScoreParts,
    Severity,
)
from app.services.offers import get_offer, save_offer
from app.services.orgs import create_org

EMPTY_TIER = OfferTier(creators=[], slots=[], internal_assets=[], total_eur=0)


def _creator(
    creator_id: int,
    name: str,
    price: float,
    *,
    included: bool,
    severity: Severity = "clean",
    findings: list[Finding] | None = None,
) -> OfferCreator:
    return OfferCreator(
        creator_id=creator_id,
        name=name,
        match_score=0.5,
        score_parts=ScoreParts(engagement_momentum=0.5),
        severity=severity,
        findings=findings or [],
        median_views_10=100_000,
        cpm_eur=price / 100,
        price_eur=price,
        included=included,
        concepts=[],
    )


def sample_offer() -> Offer:
    exposure = Exposure(
        id=7,
        creator_id=3,
        creator_name="Selly",
        brand="Coca-Cola",
        category="soft_drinks",
        exposure_type="paid_ad",
        platform="tiktok",
        post_url="https://www.tiktok.com/@selly/video/1",
        posted_at=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        evidence_url="https://www.tiktok.com/@selly/video/1",
    )
    blocked = _creator(
        3,
        "Selly",
        3000.0,
        included=False,
        severity="hard_block",
        findings=[
            Finding(
                severity="hard_block",
                reason="Paid Coca-Cola post 4 days ago, inside the 60-day cooldown",
                exposure=exposure,
            )
        ],
    )
    return Offer(
        id=0,
        source="brief",
        brand="Pepsi",
        category="soft_drinks",
        created_at=datetime(2026, 12, 12, 10, 0, tzinfo=UTC),
        parsed_brief=ParsedBrief(
            brand="Pepsi",
            category="soft_drinks",
            budget_eur=4000,
            target_age_bands=["18-24"],
            target_countries=["RO"],
            objectives=[],
            mandatory_messages=[],
            exclusions=["alcohol"],
        ),
        competitors=["Coca-Cola"],
        cooldown_days=60,
        tier1=OfferTier(
            creators=[
                _creator(1, "Alpha", 2500.0, included=True),
                _creator(2, "Bravo", 2000.0, included=False),
            ],
            slots=[],
            internal_assets=[],
            total_eur=2500.0,
        ),
        tier2=EMPTY_TIER,
        excluded=[blocked],
        share_token="",
    )


def test_save_then_get_round_trips(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    assert saved.id > 0
    assert len(saved.share_token) >= 16
    assert get_offer(conn, org.id, saved.id) == saved
    row = conn.execute(
        "SELECT org_id, source, total_eur FROM offers WHERE id = ?", (saved.id,)
    ).fetchone()
    assert row["org_id"] == org.id
    assert row["source"] == "brief"
    assert row["total_eur"] == saved.tier1.total_eur


def test_get_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    other = create_org(conn, "Other Org")
    assert get_offer(conn, other.id, saved.id) is None


def test_offer_api_returns_saved_offer(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = client.get(f"/api/offers/{saved.id}", headers=org_headers)
    assert r.status_code == 200, r.text
    assert Offer.model_validate(r.json()) == saved
    body = r.json()
    for creator in [*body["tier1"]["creators"], *body["excluded"]]:
        assert creator["median_views_10"] is not None
        assert creator["cpm_eur"] is not None


def test_saved_offer_starts_as_a_draft(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.status == "draft"
    assert offer.edits == {}
    assert offer.updated_at is None
    assert offer.archived_at is None


def test_database_made_before_gets_the_columns(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "before_123.db")
    old.execute(
        "CREATE TABLE offers (id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, source TEXT NOT"
        " NULL, brand TEXT NOT NULL, category TEXT NOT NULL, competitors_json TEXT NOT NULL"
        " DEFAULT '[]', cooldown_days INTEGER NOT NULL DEFAULT 60, excluded_json TEXT NOT NULL"
        " DEFAULT '[]', source_campaign_id INTEGER, parsed_brief_json TEXT, tier1_json TEXT,"
        " tier2_json TEXT, total_eur REAL, share_token TEXT UNIQUE, created_at TEXT NOT NULL)"
    )
    old.commit()
    create_tables(old)
    columns = {r[1] for r in old.execute("PRAGMA table_info(offers)")}
    assert {"status", "edits_json", "updated_at", "archived_at"} <= columns
    tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "offer_events" in tables
    old.close()


def test_offer_api_404s(client: TestClient, conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    other = create_org(conn, "Other Org")
    r = client.get(f"/api/offers/{saved.id}", headers={"X-Org-Id": str(other.id)})
    assert r.status_code == 404
    unknown = client.get(f"/api/offers/{saved.id + 1}", headers={"X-Org-Id": str(org.id)})
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == f"Unknown offer: {saved.id + 1}"
