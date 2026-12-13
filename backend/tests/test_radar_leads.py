"""Unconfirmed leads: suspected ads with no paid label from watchlist creators (#114)."""

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api import creators as creators_api
from app.config import data_dir, load_pricing
from app.graphs.radar import cluster_campaigns, load_paid_posts
from app.models.schemas import Organization, RadarLead, SponsorCreate
from app.services.brand_contacts import import_contacts
from app.services.content import IngestedPost, upsert_content_items
from app.services.ledger import _prune  # pyright: ignore[reportPrivateUsage]
from app.services.orgs import add_sponsor, create_org
from app.services.radar_leads import (
    REP_DEFAULT_NOTE,
    LeadBrand,
    LeadNotFoundError,
    confirm_leads,
    dismiss_leads,
    lead_brand,
    list_leads,
)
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
    time: str = "20:54:35",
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
                posted_at=f"{day}T{time}+00:00",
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
    # The contacts file names the account's brand (#161).
    assert (lead.brand, lead.category, lead.creators) == ("Tasi Home Studio", None, ["Alina"])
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


# --- #161: brand from the contacts file, story series, confirm and dismiss ----------------


def contact(conn: sqlite3.Connection, org: Organization, brand: str, *handles: str) -> None:
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": brand,
                "handles": list(handles),
                "value": f"hello@{handles[0]}.ro",
                "kind": "generic",
                "sourceUrl": f"https://{handles[0]}.ro/contact",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )


def test_dismissal_table_exists(conn: sqlite3.Connection, org: Organization) -> None:
    item_id = item(conn, outsider(conn, org, "Alina"), "d1")
    sql = (
        "INSERT INTO lead_dismissals (org_id, content_item_id, dismissed_at)"
        " VALUES (?, ?, '2026-12-13')"
    )
    conn.execute(sql, (org.id, item_id))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, (org.id, item_id))


def test_contact_handle_maps_to_catalog_brand(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Dr. Max", category="beauty"))
    contact(conn, org, "Dr. Max", "drmaxfarmacie")
    item(conn, outsider(conn, org, "Adela"), "p1", brand="drmaxfarmacie", story=False)
    assert lead_brand(conn, org.id, "drmaxfarmacie") == LeadBrand("Dr. Max", "beauty", True)
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert (lead.brand, lead.category) == ("Dr. Max", "beauty")
    assert lead.contact is not None and lead.contact.value == "hello@drmaxfarmacie.ro"


def test_contact_handle_without_catalog_shows_contact_name(
    conn: sqlite3.Connection, org: Organization
) -> None:
    contact(conn, org, "Tasi Home Studio", "tasihomestudio")
    item(conn, outsider(conn, org, "Alina"), "s1")
    assert lead_brand(conn, org.id, "tasihomestudio") == LeadBrand("Tasi Home Studio", None, False)
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert (lead.brand, lead.category) == ("Tasi Home Studio", None)


def test_unknown_handle_keeps_the_handle(conn: sqlite3.Connection, org: Organization) -> None:
    assert lead_brand(conn, org.id, "vladila.official") == LeadBrand(
        "vladila.official", None, False
    )


def test_two_handles_of_one_brand_are_one_lead(conn: sqlite3.Connection, org: Organization) -> None:
    contact(conn, org, "Fratelli", "fratelli_bucharest", "fratelligrup")
    item(conn, outsider(conn, org, "Theo"), "f1", brand="fratelli_bucharest", story=False)
    item(conn, outsider(conn, org, "Ana"), "f2", brand="fratelligrup", story=False)
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert (lead.brand, lead.creators) == ("Fratelli", ["Theo", "Ana"])


def test_story_series_is_one_row(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    ids = [
        item(conn, alina, f"s{n}", time=t)
        for n, t in enumerate(["20:02:57", "20:19:15", "20:25:37", "20:31:10"])
    ]
    screenshot("s0")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    [row] = lead.evidence
    assert row.content_item_id == ids[0]
    assert row.content_item_ids == ids
    assert row.url.endswith("/s0/")
    assert row.last_posted_at is not None and row.last_posted_at.isoformat().startswith(
        "2026-12-11T20:31:10"
    )
    assert row.screenshot_url is not None


def test_stories_on_two_days_or_by_two_creators_are_two_rows(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina, bianca = outsider(conn, org, "Alina"), outsider(conn, org, "Bianca")
    item(conn, alina, "a1", day="2026-12-10")
    item(conn, alina, "a2", day="2026-12-11")
    item(conn, bianca, "b1", day="2026-12-11", time="20:00:00")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert [len(e.content_item_ids) for e in lead.evidence] == [1, 1, 1]
    assert all(e.last_posted_at is None for e in lead.evidence)


def test_posts_are_never_a_series(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    item(conn, alina, "p1", story=False, time="10:00:00")
    item(conn, alina, "p2", story=False, time="11:00:00")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert [len(e.content_item_ids) for e in lead.evidence] == [1, 1]


def rep_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM brand_exposures WHERE detector = 'rep' ORDER BY content_item_id"
    ).fetchall()


def test_confirm_writes_a_rep_paid_row(conn: sqlite3.Connection, org: Organization) -> None:
    alina = outsider(conn, org, "Alina")
    contact(conn, org, "Tasi Home Studio", "tasihomestudio")
    first, second = item(conn, alina, "c1"), item(conn, alina, "c2", time="21:00:00")
    screenshot("c1")
    confirm_leads(conn, org.id, [first, second], "  Same deco shop as last month  ")
    rows = rep_rows(conn)
    assert [r["content_item_id"] for r in rows] == [first, second]
    row = rows[0]
    assert (row["brand"], row["category"], row["exposure_type"], row["in_catalog"]) == (
        "Tasi Home Studio",
        "uncategorized",
        "paid_ad",
        0,
    )
    assert row["matched_text"] == "Same deco shop as last month"
    assert row["creator_id"] == alina and row["confidence"] == 1.0
    assert row["posted_at"] == "2026-12-11T20:54:35+00:00"
    assert row["evidence_url"].endswith("/c1/")
    assert row["evidence_frame_path"] is not None and rows[1]["evidence_frame_path"] is None


def test_confirm_without_note_uses_the_default_and_the_catalog(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Pinko", category="fashion", name_variants=["pinkobucharest"]),
    )
    pinko = item(conn, outsider(conn, org, "Bianca"), "p1", brand="pinkobucharest", story=False)
    confirm_leads(conn, org.id, [pinko], None)
    [row] = rep_rows(conn)
    assert (row["brand"], row["category"], row["in_catalog"]) == ("Pinko", "fashion", 1)
    assert row["matched_text"] == REP_DEFAULT_NOTE


def test_confirmed_lead_leaves_the_list_and_clusters(
    conn: sqlite3.Connection, org: Organization
) -> None:
    item_id = item(conn, outsider(conn, org, "Alina"), "s1")
    confirm_leads(conn, org.id, [item_id], "paid")
    assert list_leads(conn, org.id, TODAY, MEDIA, CFG) == []
    [cluster] = cluster_campaigns(load_paid_posts(conn, org.id, CFG), TODAY, CFG)
    assert cluster.brand == "tasihomestudio"
    assert [p.content_item_id for p in cluster.posts] == [item_id]


def test_confirm_twice_is_refused_and_keeps_one_row(
    conn: sqlite3.Connection, org: Organization
) -> None:
    item_id = item(conn, outsider(conn, org, "Alina"), "s1")
    confirm_leads(conn, org.id, [item_id], None)
    with pytest.raises(LeadNotFoundError):
        confirm_leads(conn, org.id, [item_id], None)
    assert len(rep_rows(conn)) == 1


def test_confirmed_lead_survives_a_layer1_rerun(
    conn: sqlite3.Connection, org: Organization
) -> None:
    item_id = item(conn, outsider(conn, org, "Alina"), "s1")
    confirm_leads(conn, org.id, [item_id], None)
    _prune(conn, item_id, [])
    assert len(rep_rows(conn)) == 1


def test_dismissed_lead_is_hidden_and_survives_a_reimport(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    item_id = item(conn, alina, "s1")
    item(conn, alina, "p1", brand="metapic_ro", story=False)
    dismiss_leads(conn, org.id, [item_id])
    dismiss_leads(conn, org.id, [])  # nothing to do
    assert [lead.brand for lead in list_leads(conn, org.id, TODAY, MEDIA, CFG)] == ["@metapic_ro"]
    assert item(conn, alina, "s1") == item_id  # the Chrome re-import upserts it again
    assert [lead.brand for lead in list_leads(conn, org.id, TODAY, MEDIA, CFG)] == ["@metapic_ro"]
    assert rep_rows(conn) == []


def test_ids_that_are_not_current_leads_write_nothing(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    good = item(conn, alina, "s1")
    roster = item(conn, _creator(conn, org.id, "Roster"), "r1")
    no_ad = item(conn, alina, "n1", decision="none")
    other = create_org(conn, "Other Org")
    foreign = item(conn, outsider(conn, other, "Stranger"), "x1")
    for bad in (roster, no_ad, foreign, 999_999):
        with pytest.raises(LeadNotFoundError):
            confirm_leads(conn, org.id, [good, bad], None)
        with pytest.raises(LeadNotFoundError):
            dismiss_leads(conn, org.id, [good, bad])
    assert rep_rows(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM lead_dismissals").fetchone()[0] == 0


def test_confirm_and_dismiss_routes(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)
    alina = outsider(conn, org, "Alina")
    tasi = item(conn, alina, "s1")
    metapic = item(conn, alina, "p1", brand="metapic_ro", story=False)
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    body = {"content_item_ids": [tasi], "note": "Seen the link sticker"}
    assert client.post("/api/radar/leads/confirm", json=body, headers=other).status_code == 404
    assert (
        client.post("/api/radar/leads/confirm", json=body, headers=org_headers).status_code == 204
    )
    dismiss = {"content_item_ids": [metapic]}
    assert client.post("/api/radar/leads/dismiss", json=dismiss, headers=other).status_code == 404
    assert (
        client.post("/api/radar/leads/dismiss", json=dismiss, headers=org_headers).status_code
        == 204
    )
    assert client.get("/api/radar/leads", headers=org_headers).json() == []
    [row] = rep_rows(conn)
    assert row["matched_text"] == "Seen the link sticker"
    empty: dict[str, list[int]] = {"content_item_ids": []}
    assert (
        client.post("/api/radar/leads/dismiss", json=empty, headers=org_headers).status_code == 422
    )
    long_note = {"content_item_ids": [tasi], "note": "x" * 501}
    assert (
        client.post("/api/radar/leads/confirm", json=long_note, headers=org_headers).status_code
        == 422
    )


def test_story_series_day_is_the_bucharest_day(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    # Across UTC midnight, within one Bucharest day (01:30 and 02:20 on 11 Dec): one series.
    item(conn, alina, "a1", day="2026-12-10", time="23:30:00")
    item(conn, alina, "a2", day="2026-12-11", time="00:20:00")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert [len(e.content_item_ids) for e in lead.evidence] == [2]


def test_story_series_splits_at_bucharest_midnight(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alina = outsider(conn, org, "Alina")
    # Inside one UTC day, across Bucharest midnight (23:30 on 11 Dec, 00:20 on 12 Dec): two rows.
    item(conn, alina, "a1", day="2026-12-11", time="21:30:00")
    item(conn, alina, "a2", day="2026-12-11", time="22:20:00")
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert [len(e.content_item_ids) for e in lead.evidence] == [1, 1]


def test_leads_read_the_catalog_and_contact_handles_once(
    conn: sqlite3.Connection, org: Organization
) -> None:
    # #185 S1 pattern: the brand of a handle was read per row.
    add_sponsor(conn, org.id, SponsorCreate(brand="Lidl", category="grocery_retail"))
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Tasi Home Studio",
                "handles": [f"tasi{n}" for n in range(20)],
                "value": "hello@tasi.ro",
                "kind": "generic",
                "sourceUrl": "https://tasi.ro/contact",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    alina = outsider(conn, org, "Alina")
    ids = [item(conn, alina, f"p{n}", brand=f"tasi{n}", story=False) for n in range(20)]
    reads: list[str] = []
    conn.set_trace_callback(lambda sql: reads.append(sql) if "json_each" in sql else None)
    try:
        confirm_leads(conn, org.id, ids, None)
    finally:
        conn.set_trace_callback(None)
    assert len(reads) == 1
    assert len(rep_rows(conn)) == 20
    other = outsider(conn, org, "Bianca")
    item(conn, other, "q1", brand="tasi3", story=False)
    reads.clear()
    conn.set_trace_callback(lambda sql: reads.append(sql) if "json_each" in sql else None)
    try:
        list_leads(conn, org.id, TODAY, MEDIA, CFG)
    finally:
        conn.set_trace_callback(None)
    assert len(reads) == 1


def test_a_lead_above_200_items_can_be_confirmed_and_dismissed(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)
    alina = outsider(conn, org, "Alina")
    ids = [item(conn, alina, f"m{n}", time=f"{n // 60:02d}:{n % 60:02d}:00") for n in range(250)]
    [lead] = list_leads(conn, org.id, TODAY, MEDIA, CFG)
    assert sorted(i for e in lead.evidence for i in e.content_item_ids) == sorted(ids)
    confirm = {"content_item_ids": ids[:210]}
    assert (
        client.post("/api/radar/leads/confirm", json=confirm, headers=org_headers).status_code
        == 204
    )
    assert len(rep_rows(conn)) == 210
    dismiss = {"content_item_ids": ids[210:]}
    assert (
        client.post("/api/radar/leads/dismiss", json=dismiss, headers=org_headers).status_code
        == 204
    )
    too_many = {"content_item_ids": list(range(1, 1002))}
    assert (
        client.post("/api/radar/leads/dismiss", json=too_many, headers=org_headers).status_code
        == 422
    )
