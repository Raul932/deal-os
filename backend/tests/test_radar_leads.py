"""Unconfirmed leads: suspected ads with no paid label from watchlist creators (#114)."""

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.config import data_dir, load_pricing
from app.models.schemas import Organization, RadarLead, SponsorCreate
from app.services.brand_contacts import import_contacts
from app.services.content import IngestedPost, upsert_content_items
from app.services.orgs import add_sponsor, create_org
from app.services.radar_leads import list_leads
from tests.test_inbound import _creator  # pyright: ignore[reportPrivateUsage]

TODAY = date(2026, 12, 12)
CFG = load_pricing()
MEDIA = "http://test/"


def outsider(conn: sqlite3.Connection, org: Organization, name: str) -> int:
    creator_id = _creator(conn, org.id, name)
    conn.execute("UPDATE creators SET is_roster = 0 WHERE id = ?", (creator_id,))
    conn.commit()
    return creator_id


def item(
    conn: sqlite3.Connection,
    creator_id: int,
    external_id: str,
    brand: str | None = "tasihomestudio",
    decision: str | None = "suspected",
    day: str = "2026-12-11",
    story: bool = True,
) -> int:
    upsert_content_items(
        conn,
        creator_id,
        [
            IngestedPost(
                platform="instagram",
                external_id=external_id,
                url=f"https://www.instagram.com/stories/x/{external_id}/",
                caption="@tasihomestudio",
                posted_at=f"{day}T20:54:35+00:00",
                views=None,
                comments_count=None,
                is_story=story,
                ad_decision=decision,  # type: ignore[arg-type]
                ad_reason="Link sticker, brand tagged",
                ad_brand=brand,
            )
        ],
    )
    conn.commit()
    row = conn.execute(
        "SELECT id FROM content_items WHERE creator_id = ? AND external_id = ?",
        (creator_id, external_id),
    ).fetchone()
    return row["id"]


def screenshot(external_id: str) -> None:
    shot = data_dir() / "imports" / "chrome" / "instagram" / "screens" / f"{external_id}.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(b"\x89PNGfake")


def test_suspected_story_is_a_lead_with_screenshot_and_contact(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    item_id = item(conn, alina, "story-1")
    screenshot("story-1")
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Tasi Home Studio",
                "handles": ["tasihomestudio"],
                "value": "hello@tasi.ro",
                "kind": "generic",
                "sourceUrl": "https://tasi.ro/contact",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert (lead.brand, lead.category, lead.creators) == ("@tasihomestudio", None, ["Alina"])
    assert (lead.first_seen, lead.last_seen) == (date(2026, 12, 11), date(2026, 12, 11))
    [evidence] = lead.evidence
    assert (evidence.content_item_id, evidence.creator_id, evidence.is_story) == (
        item_id,
        alina,
        True,
    )
    assert evidence.reason == "Link sticker, brand tagged"
    assert evidence.screenshot_url is not None
    assert evidence.screenshot_url.startswith(MEDIA) and evidence.screenshot_url.endswith(".png")
    assert lead.contact is not None and lead.contact.value == "hello@tasi.ro"


def test_what_is_not_a_lead(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    roster = _creator(conn, org.id, "Roster")
    item(conn, roster, "r1")
    item(conn, alina, "none", decision="none")
    item(conn, alina, "paid", decision="paid")
    item(conn, alina, "nobrand", brand=None)
    item(conn, alina, "old", day="2026-08-01")
    item(conn, alina, "future", day="2026-12-20")
    ledgered = item(conn, alina, "ledger")
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, confidence, posted_at) VALUES (?, ?, 'Tasi', 'fashion', 'paid_ad', 0.9,"
        " '2026-12-11')",
        (alina, ledgered),
    )
    other = create_org(conn, "Other Org")
    stranger = outsider(conn, other, "Stranger")
    item(conn, stranger, "s1")
    conn.commit()
    assert list_leads(conn, org.id, TODAY, MEDIA, CFG) == []
    assert [lead.creators for lead in list_leads(conn, other.id, TODAY, MEDIA, CFG)] == [
        ["Stranger"]
    ]


def test_an_unpaid_exposure_does_not_hide_a_lead(
    conn: sqlite3.Connection, org: Organization
) -> None:  # review S5
    alina = outsider(conn, org, "Alina")
    seen = item(conn, alina, "visual")
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, confidence, posted_at) VALUES (?, ?, 'Tasi', 'fashion',"
        " 'organic_visual', 0.9, '2026-12-11')",
        (alina, seen),
    )
    conn.commit()
    assert [lead.creators for lead in list_leads(conn, org.id, TODAY, MEDIA, CFG)] == [["Alina"]]


def test_items_group_by_brand_and_catalog_names_win(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Pinko", category="fashion", name_variants=["pinkobucharest"]),
    )
    alina, bianca = outsider(conn, org, "Alina"), outsider(conn, org, "Bianca")
    item(conn, alina, "a1", day="2026-12-09")
    item(conn, bianca, "b1", day="2026-12-11")
    item(conn, bianca, "b2", brand="pinkobucharest", day="2026-12-05", story=False)
    leads = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert [(lead.brand, lead.category) for lead in leads] == [
        ("@tasihomestudio", None),
        ("Pinko", "fashion"),
    ]
    tasi = leads[0]
    assert tasi.creators == ["Alina", "Bianca"]
    assert [e.creator_name for e in tasi.evidence] == ["Alina", "Bianca"]
    assert (tasi.first_seen, tasi.last_seen) == (date(2026, 12, 9), date(2026, 12, 11))
    assert leads[1].evidence[0].screenshot_url is None


def test_leads_route_is_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)
    item(conn, outsider(conn, org, "Alina"), "story-9", day="2026-12-11")
    r = client.get("/api/radar/leads", headers=org_headers)
    assert r.status_code == 200
    leads = [RadarLead.model_validate(x) for x in r.json()]
    assert [lead.brand for lead in leads] == ["@tasihomestudio"]
    other = create_org(conn, "Other Org")
    assert client.get("/api/radar/leads", headers={"X-Org-Id": str(other.id)}).json() == []


def test_a_brand_name_guess_is_not_shown_as_a_handle(
    conn: sqlite3.Connection, org: Organization
) -> None:
    item(conn, outsider(conn, org, "Gabriela"), "story-mb", brand="moon boot")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert lead.brand == "Moon Boot"
