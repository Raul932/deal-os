"""Ads this week (#165): every outside creator's paid post and story of the last 7 days."""

import json
import sqlite3
from datetime import UTC, date

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.models.schemas import AdWallItem, Organization, SponsorCreate
from app.services.ad_wall import list_ad_wall
from app.services.brand_contacts import best_contact, contact_checker, import_contacts
from app.services.orgs import add_sponsor, create_org
from tests.test_inbound import _creator  # pyright: ignore[reportPrivateUsage]

TODAY = date(2026, 12, 13)
MEDIA = "http://test/"

_posts = 0


def outsider(conn: sqlite3.Connection, org: Organization, name: str) -> int:
    creator_id = _creator(conn, org.id, name)
    conn.execute("UPDATE creators SET is_roster = 0 WHERE id = ?", (creator_id,))
    conn.commit()
    return creator_id


def exposure(
    conn: sqlite3.Connection,
    creator_id: int,
    posted_at: str,
    brand: str = "Borotalco",
    exposure_type: str = "paid_ad",
    story: bool = False,
    frame: str | None = "media/frames/x.png",
) -> int:
    """A post and its ledger row; returns the ledger row's id."""
    global _posts
    _posts += 1
    cur = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, posted_at, is_story)"
        " VALUES (?, 'instagram', ?, ?, ?, ?)",
        (creator_id, f"p{_posts}", f"https://www.instagram.com/p/p{_posts}/", posted_at, story),
    )
    row = conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, evidence_frame_path, confidence, posted_at)"
        " VALUES (?, ?, ?, 'beauty', ?, ?, 0.9, ?)",
        (creator_id, cur.lastrowid, brand, exposure_type, frame, posted_at),
    )
    conn.commit()
    assert row.lastrowid is not None
    return row.lastrowid


def campaign(conn: sqlite3.Connection, org_id: int, ids: list[int], current: bool = True) -> int:
    cur = conn.execute(
        "INSERT INTO campaigns (org_id, brand, exposure_ids_json, is_current)"
        " VALUES (?, 'B', ?, ?)",
        (org_id, json.dumps(ids), int(current)),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def ids(items: list[AdWallItem]) -> list[int]:
    return [i.exposure.id for i in items]


def test_window_is_today_and_the_six_days_before(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    today = exposure(conn, alina, "2026-12-13T12:00:00.000Z")
    sixth = exposure(conn, alina, "2026-12-07T12:00:00+00:00", story=True)
    exposure(conn, alina, "2026-12-06T12:00:00.000Z")
    exposure(conn, alina, "2026-12-14T12:00:00.000Z")
    assert ids(list_ad_wall(conn, org.id, TODAY, MEDIA)) == [today, sixth]


def test_window_days_are_bucharest_days_not_utc_days(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    # Bucharest is UTC+2 in December: both posts fall on 2026-12-06 in UTC.
    too_old = exposure(conn, alina, "2026-12-06T21:30:00Z")  # 23:30 on 12-06 local: 7 days ago
    oldest = exposure(conn, alina, "2026-12-06T22:10:00Z")  # 00:10 on 12-07 local: 6 days ago
    tomorrow = exposure(conn, alina, "2026-12-13T22:10:00Z")  # 00:10 on 12-14 local
    last = exposure(conn, alina, "2026-12-13T21:50:00Z")  # 23:50 on 12-13 local: today
    assert too_old not in ids(list_ad_wall(conn, org.id, TODAY, MEDIA))
    assert ids(list_ad_wall(conn, org.id, TODAY, MEDIA)) == [last, oldest]
    assert tomorrow not in ids(list_ad_wall(conn, org.id, TODAY, MEDIA))
    # The zone is injectable: in UTC both 12-06 posts are 7 days ago and 12-13 22:10Z is today.
    utc = ids(list_ad_wall(conn, org.id, TODAY, MEDIA, tz=UTC))
    assert utc == [tomorrow, last]


def test_only_outside_creators_paid_rows_of_the_org(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    roster = _creator(conn, org.id, "Roster")
    paid = exposure(conn, alina, "2026-12-12T12:00:00.000Z")
    exposure(conn, alina, "2026-12-12T12:00:00.000Z", exposure_type="organic_visual")
    exposure(conn, roster, "2026-12-12T12:00:00.000Z")
    other = create_org(conn, "Other Org")
    stranger = exposure(conn, outsider(conn, other, "Stranger"), "2026-12-12T12:00:00.000Z")
    assert ids(list_ad_wall(conn, org.id, TODAY, MEDIA)) == [paid]
    assert ids(list_ad_wall(conn, other.id, TODAY, MEDIA)) == [stranger]


def test_newest_first_across_timestamp_formats(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    # As strings "...+00:00" sorts before "...000Z"; parsed, the +00:00 one is newer.
    older = exposure(conn, alina, "2026-12-12T09:52:07.000Z")
    newer = exposure(conn, alina, "2026-12-12T09:53:47+00:00")
    tie_a = exposure(conn, alina, "2026-12-10T12:00:00Z")
    tie_b = exposure(conn, alina, "2026-12-10T12:00:00Z")
    assert ids(list_ad_wall(conn, org.id, TODAY, MEDIA)) == [newer, older, tie_b, tie_a]


def test_item_fields(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    in_campaign = exposure(conn, alina, "2026-12-12T12:00:00Z", story=True)
    in_past = exposure(conn, alina, "2026-12-11T12:00:00Z", brand="Persil", frame=None)
    loose = exposure(conn, alina, "2026-12-10T12:00:00Z", brand="FOREO")
    current = campaign(conn, org.id, [in_campaign])
    campaign(conn, org.id, [in_past], current=False)
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Borotalco",
                "handles": ["borotalco.ro"],
                "value": "hello@borotalco.ro",
                "kind": "generic",
                "sourceUrl": "https://borotalco.ro/contact",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    by_id = {i.exposure.id: i for i in list_ad_wall(conn, org.id, TODAY, MEDIA)}
    first = by_id[in_campaign]
    assert (first.campaign_id, first.brand_has_contact) == (current, True)
    assert first.exposure.evidence_frame_url == MEDIA + "media/frames/x.png"
    assert first.exposure.is_story is True
    assert first.exposure.creator_name == "Alina"
    assert (by_id[in_past].campaign_id, by_id[in_past].brand_has_contact) == (None, False)
    assert by_id[in_past].exposure.evidence_frame_url is None
    assert by_id[loose].campaign_id is None


def test_route_is_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)
    paid = exposure(conn, outsider(conn, org, "Alina"), "2026-12-12T12:00:00Z")
    r = client.get("/api/radar/ads-this-week", headers=org_headers)
    assert r.status_code == 200
    items = [AdWallItem.model_validate(x) for x in r.json()]
    assert ids(items) == [paid]
    assert items[0].exposure.evidence_frame_url is not None
    assert items[0].exposure.evidence_frame_url.endswith("/media/frames/x.png")
    other = create_org(conn, "Other Org")
    assert client.get("/api/radar/ads-this-week", headers={"X-Org-Id": str(other.id)}).json() == []


def test_contact_checker_agrees_with_best_contact(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Coca-Cola", category="soft_drinks", name_variants=["Coke"]),
    )
    contact = {"kind": "generic", "sourceUrl": "https://x.ro/contact", "foundAt": "2026-12-12"}
    import_contacts(
        conn,
        org.id,
        [
            {**contact, "brand": "Coca-Cola", "handles": [], "value": "hi@coke.ro"},
            {**contact, "brand": "Borotalco", "handles": ["borotalco.ro"], "value": "a@b.ro"},
            {**contact, "brand": "Gone", "handles": [], "value": "gone@x.ro"},
        ],
        [],
    )
    conn.execute("UPDATE brand_contacts SET status = 'opted_out' WHERE brand = 'Gone'")
    conn.commit()
    import_contacts(
        conn,
        org.id,
        [
            {**contact, "brand": "Persil", "handles": [], "value": "+40 721 000 000"},
            {**contact, "brand": "Lidl", "handles": [], "value": "https://lidl.ro/contact"},
        ],
        [],
    )
    has = contact_checker(conn, org.id)
    brands = ["Coca-Cola", "Coke", "coca cola", "@borotalco.ro", "Borotalco", "Gone", "Pepsi"]
    for brand in [*brands, "Persil", "Lidl"]:
        assert has(brand) == (best_contact(conn, org.id, brand) is not None), brand
    assert [has(b) for b in ["Coke", "@borotalco.ro", "Gone", "Pepsi"]] == [
        True,
        True,
        False,
        False,
    ]
