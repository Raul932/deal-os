"""The outreach log (#160): `POST /api/brand-outreach`, `GET /api/brand-outreach/latest` and
`Opportunity.last_outreach`."""

import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.graphs.radar import run_scan
from app.models.schemas import BrandOutreach, Organization, OutreachCreate
from app.services.brand_contacts import best_contact, import_contacts
from app.services.brand_outreach import latest_outreach, log_outreach
from app.services.offers import save_offer
from app.services.orgs import create_org
from tests.test_brand_contacts import row
from tests.test_llm import FakeClient
from tests.test_offers import sample_offer
from tests.test_pitches_api import scanned_campaign_id
from tests.test_radar import TODAY
from tests.test_radar_graph import ANSWER

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def test_post_stores_the_row_with_its_channel(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    channels: dict[str, str] = {}
    for action in ("copy_email", "copy_form", "open_form"):
        r = client.post(
            "/api/brand-outreach",
            headers={"X-Org-Id": str(org.id)},
            json={"brand": "Lidl", "action": action},
        )
        assert r.status_code == 201
        out = BrandOutreach.model_validate(r.json())
        assert out.brand == "Lidl" and out.action == action
        channels[action] = out.channel
    assert channels == {"copy_email": "email", "copy_form": "form", "open_form": "form"}
    assert conn.execute("SELECT count(*) FROM brand_outreach").fetchone()[0] == 3


def test_post_keeps_the_references(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    import_contacts(conn, org.id, [row()], [])
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    offer = save_offer(conn, org.id, sample_offer())
    r = client.post(
        "/api/brand-outreach",
        headers={"X-Org-Id": str(org.id)},
        json={
            "brand": "Lidl",
            "action": "copy_email",
            "contact_id": contact.id,
            "offer_id": offer.id,
        },
    )
    assert r.status_code == 201
    stored = conn.execute("SELECT contact_id, offer_id, campaign_id FROM brand_outreach").fetchone()
    assert tuple(stored) == (contact.id, offer.id, None)


def test_empty_brand_is_422(client: TestClient, org: Organization) -> None:
    headers = {"X-Org-Id": str(org.id)}
    for brand in ("", "   "):
        r = client.post(
            "/api/brand-outreach", headers=headers, json={"brand": brand, "action": "copy_email"}
        )
        assert r.status_code == 422
    r = client.post(
        "/api/brand-outreach", headers=headers, json={"brand": "Lidl", "action": "send"}
    )
    assert r.status_code == 422


def test_another_orgs_reference_is_404(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other Org")
    import_contacts(conn, other.id, [row()], [])
    contact = best_contact(conn, other.id, "Lidl")
    assert contact is not None
    offer = save_offer(conn, other.id, sample_offer())
    campaign_id = scanned_campaign_id(conn, other)
    headers = {"X-Org-Id": str(org.id)}
    for ref in (
        {"contact_id": contact.id},
        {"offer_id": offer.id},
        {"campaign_id": campaign_id},
    ):
        r = client.post(
            "/api/brand-outreach",
            headers=headers,
            json={"brand": "Lidl", "action": "copy_email", **ref},
        )
        assert r.status_code == 404
    assert conn.execute("SELECT count(*) FROM brand_outreach").fetchone()[0] == 0


def test_latest_is_the_newest_across_name_variants(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    log_outreach(conn, org.id, OutreachCreate(brand="LIDL", action="copy_form"), NOW)
    log_outreach(
        conn, org.id, OutreachCreate(brand="Lidl", action="copy_email"), NOW + timedelta(days=1)
    )
    log_outreach(
        conn, org.id, OutreachCreate(brand="Kaufland", action="copy_email"), NOW + timedelta(days=2)
    )
    headers = {"X-Org-Id": str(org.id)}
    r = client.get("/api/brand-outreach/latest", headers=headers, params={"brand": "lidl"})
    assert r.status_code == 200
    latest = BrandOutreach.model_validate(r.json())
    assert (latest.brand, latest.action) == ("Lidl", "copy_email")
    assert latest.created_at == NOW + timedelta(days=1)
    first = latest_outreach(conn, org.id, "L.I.D.L")
    assert first is not None and first.id == latest.id
    r = client.get("/api/brand-outreach/latest", headers=headers, params={"brand": "Penny"})
    assert r.status_code == 200 and r.json() is None


def test_outreach_is_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    log_outreach(conn, org.id, OutreachCreate(brand="Lidl", action="copy_email"), NOW)
    other = create_org(conn, "Other Org")
    r = client.get(
        "/api/brand-outreach/latest",
        headers={"X-Org-Id": str(other.id)},
        params={"brand": "Lidl"},
    )
    assert r.status_code == 200 and r.json() is None
    assert latest_outreach(conn, org.id, "Lidl") is not None


def test_last_outreach_survives_a_rescan(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    campaign_id = scanned_campaign_id(conn, org)
    headers = {"X-Org-Id": str(org.id)}
    r = client.post(
        "/api/brand-outreach",
        headers=headers,
        json={"brand": "Glovo", "action": "copy_email", "campaign_id": campaign_id},
    )
    assert r.status_code == 201
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    opportunities = client.get("/api/radar/opportunities", headers=headers).json()
    glovo = next(o for o in opportunities if o["brand"] == "Glovo")
    assert glovo["last_outreach"]["action"] == "copy_email"
    assert glovo["last_outreach"]["channel"] == "email"
    others = [o for o in opportunities if o["brand"] != "Glovo"]
    assert others and all(o["last_outreach"] is None for o in others)
