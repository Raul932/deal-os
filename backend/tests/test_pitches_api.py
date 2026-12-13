"""`POST /api/pitches` (#35): an offer or a Radar campaign → a validated `PitchEmail`."""

import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.graphs.radar import run_scan
from app.models.schemas import Organization, PitchEmail
from app.services.brand_contacts import best_contact
from app.services.llm import ModelClient
from app.services.offers import save_offer
from app.services.orgs import create_org
from app.services.pitches import offer_source
from app.services.radar import list_campaigns
from tests.test_llm import FakeClient
from tests.test_offers import sample_offer
from tests.test_radar import TODAY
from tests.test_radar_graph import ANSWER, NoKey, seed_wolt_campaign

BACKEND = Path(__file__).resolve().parents[1]
OFFER_DRAFT = json.dumps(
    {
        "subject": "Propunere pentru {brand}",
        "body": "{creators}: {combined_median_views} vizualizari mediane, {tier1_total_eur}, "
        "exclusivitate {cooldown_days} zile.",
    }
)
CAMPAIGN_DRAFT = json.dumps(
    {
        "subject": "{competitor_brand} cumpara creatori",
        "body": "Din {first_seen}, {competitor_brand} a strans {total_views} vizualizari. "
        "Propunem {budget_eur}.",
    }
)


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", text))


def facts_of(fake: FakeClient) -> dict[str, str]:
    return json.loads(fake.calls[0][1])["facts"]


def scanned_campaign_id(conn: sqlite3.Connection, org: Organization) -> int:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    [campaign] = list_campaigns(conn, org.id, "/")
    return campaign.id


def test_offer_pitch(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    use_llm.append(FakeClient([OFFER_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": saved.id})
    assert r.status_code == 200
    pitch = PitchEmail.model_validate(r.json())
    facts = offer_source(saved, org.name, None).facts
    assert numbers(pitch.subject + pitch.body) <= numbers(" ".join(facts.values()))  # AC-10
    assert "2.500 €" in pitch.body
    assert pitch.evidence_bullets == ["Alpha · 100.000 vizualizări mediane"]


def test_campaign_pitch_defaults_to_best_opportunity(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    fake = FakeClient([CAMPAIGN_DRAFT])
    use_llm.append(fake)
    r = client.post("/api/pitches", headers=org_headers, json={"campaign_id": cid})
    assert r.status_code == 200
    pitch = PitchEmail.model_validate(r.json())
    facts = facts_of(fake)
    assert facts["brand"] == "Glovo" and "budget_eur" in facts
    assert numbers(pitch.subject + pitch.body) <= numbers(" ".join(facts.values()))  # AC-10
    [campaign] = client.get("/api/radar/campaigns", headers=org_headers).json()
    urls = [e["evidence_url"] for e in campaign["evidence"]]
    assert len(urls) == len(pitch.evidence_bullets) == 2
    for url, bullet in zip(urls, pitch.evidence_bullets, strict=True):
        assert bullet.endswith(" · " + url)


def test_campaign_pitch_named_brand(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    fake = FakeClient([CAMPAIGN_DRAFT])
    use_llm.append(fake)
    r = client.post(
        "/api/pitches", headers=org_headers, json={"campaign_id": cid, "brand": "Bolt Food"}
    )
    assert r.status_code == 200
    assert facts_of(fake)["brand"] == "Bolt Food"


def test_campaign_pitch_to_brand_without_opportunity(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    fake = FakeClient([json.dumps({"subject": "Pentru {brand}", "body": "{total_views}"})])
    use_llm.append(fake)
    r = client.post(
        "/api/pitches", headers=org_headers, json={"campaign_id": cid, "brand": "Pepsi"}
    )
    assert r.status_code == 200
    assert facts_of(fake)["brand"] == "Pepsi" and "budget_eur" not in facts_of(fake)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({}, 422),
        ({"offer_id": 1, "campaign_id": 1}, 422),
        ({"production_id": 1}, 422),
        ({"offer_id": 999}, 404),
        ({"campaign_id": 999}, 404),
    ],
)
def test_pitch_request_validation(
    client: TestClient, org_headers: dict[str, str], body: dict[str, int], status: int
) -> None:
    assert client.post("/api/pitches", headers=org_headers, json=body).status_code == status


def test_pitch_is_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    offer_id = save_offer(conn, org.id, sample_offer()).id
    cid = scanned_campaign_id(conn, org)
    use_llm.append(FakeClient([OFFER_DRAFT, CAMPAIGN_DRAFT]))
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert (
        client.post("/api/pitches", headers=other, json={"offer_id": offer_id}).status_code == 404
    )
    assert client.post("/api/pitches", headers=other, json={"campaign_id": cid}).status_code == 404


def test_pitch_without_key_is_503(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    offer_id = save_offer(conn, org.id, sample_offer()).id
    use_llm.append(NoKey())
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": offer_id})
    assert r.status_code == 503


def test_pitch_digit_answer_is_502(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    offer_id = save_offer(conn, org.id, sample_offer()).id
    bad = json.dumps({"subject": "Oferta", "body": "Pret 2500 euro"})
    use_llm.append(FakeClient([bad, bad]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": offer_id})
    assert r.status_code == 502


def test_pitch_unknown_placeholder_is_502(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    offer_id = save_offer(conn, org.id, sample_offer()).id
    bad = json.dumps({"subject": "Oferta", "body": "Pret {pret}"})
    use_llm.append(FakeClient([bad, bad]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": offer_id})
    assert r.status_code == 502 and "validation twice" in r.json()["detail"]


def test_pitch_never_sends() -> None:
    """The endpoint only returns text: no mail or outbound HTTP in the pitch code."""
    for path in ("app/api/pitches.py", "app/services/pitches.py"):
        source = (BACKEND / path).read_text(encoding="utf-8").lower()
        for word in ("smtp", "sendmail", "requests.post", "httpx", "urllib"):
            assert word not in source, f"{path} contains {word}"


def test_pitch_needs_org_header(client: TestClient) -> None:
    assert client.post("/api/pitches", json={"offer_id": 1}).status_code == 400


def test_offer_from_campaign_pitch_carries_campaign_evidence(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    [campaign] = client.get("/api/radar/campaigns", headers=org_headers).json()
    offer = save_offer(conn, org.id, sample_offer().model_copy(update={"source_campaign_id": cid}))
    conn.execute("UPDATE campaigns SET is_current = 0 WHERE id = ?", (cid,))
    conn.commit()
    use_llm.append(FakeClient([OFFER_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": offer.id})
    assert r.status_code == 200
    bullets = r.json()["evidence_bullets"]
    assert [b.rsplit(" · ", 1)[1] for b in bullets] == [
        e["evidence_url"] for e in campaign["evidence"]
    ]


# --- "Pitch this brand" and the named-person notice (#114) --------------------------------

SAME_BRAND_DRAFT = json.dumps(
    {
        "subject": "Urmatorul val pentru {brand}",
        "body": "Campania cu {creators} a mers. Propunem creatorii nostri, buget {budget_eur}.",
    }
)
NOTICE = "I found your address on https://wolt.com/ro/press. Reply 'stop' and I won't write again."


def wolt_person(conn: sqlite3.Connection, org: Organization) -> None:
    from app.services.brand_contacts import import_contacts

    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Wolt",
                "handles": ["adorpewolt"],
                "value": "ana@wolt.com",
                "kind": "person",
                "sourceUrl": "https://wolt.com/ro/press",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )


def test_same_brand_pitch_uses_same_brand_source(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    fake = FakeClient([SAME_BRAND_DRAFT])
    use_llm.append(fake)
    r = client.post("/api/pitches", headers=org_headers, json={"campaign_id": cid, "brand": "Wolt"})
    assert r.status_code == 200
    facts = facts_of(fake)
    assert (facts["pitch_kind"], facts["brand"]) == ("same_brand", "Wolt")
    assert "competitor_brand" not in facts
    assert NOTICE not in r.json()["body"]


def test_pitch_body_ends_with_notice_for_person_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    cid = scanned_campaign_id(conn, org)
    wolt_person(conn, org)
    use_llm.append(FakeClient([SAME_BRAND_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"campaign_id": cid, "brand": "Wolt"})
    assert r.json()["body"].endswith("\n\n" + NOTICE)


def test_offer_pitch_ends_with_notice_for_person_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    saved = save_offer(conn, org.id, sample_offer().model_copy(update={"brand": "Wolt"}))
    wolt_person(conn, org)
    use_llm.append(FakeClient([OFFER_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": saved.id})
    assert r.status_code == 200
    assert r.json()["body"].endswith("\n\n" + NOTICE)


def test_pitch_skips_an_opted_out_or_bounced_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:  # review I4
    cid = scanned_campaign_id(conn, org)
    wolt_person(conn, org)
    contact = best_contact(conn, org.id, "Wolt")
    assert contact is not None
    for status in ("opted_out", "bounced"):
        r = client.patch(
            f"/api/brand-contacts/{contact.id}", json={"status": status}, headers=org_headers
        )
        assert r.status_code == 200
        assert best_contact(conn, org.id, "Wolt") is None
        use_llm.append(FakeClient([SAME_BRAND_DRAFT]))
        r = client.post(
            "/api/pitches", headers=org_headers, json={"campaign_id": cid, "brand": "Wolt"}
        )
        assert r.status_code == 200
        assert NOTICE not in r.json()["body"] and "ana@wolt.com" not in r.json()["body"]


# --- The contact on the pitch: the modal's To line (#37) ----------------------------------


def test_offer_pitch_carries_best_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    from app.services.brand_contacts import import_contacts

    saved = save_offer(conn, org.id, sample_offer())
    import_contacts(
        conn,
        org.id,
        [
            {
                "brand": "Pepsi",
                "handles": ["pepsiromania"],
                "value": "marketing@pepsi.ro",
                "kind": "generic",
                "sourceUrl": "https://www.pepsi.ro/contact",
                "foundAt": "2026-12-12",
            }
        ],
        [],
    )
    use_llm.append(FakeClient([OFFER_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": saved.id})
    assert r.status_code == 200
    contact = r.json()["contact"]
    assert contact["value"] == "marketing@pepsi.ro"
    assert (contact["kind"], contact["status"]) == ("generic", "unverified")


def test_pitch_contact_none_without_contact(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    use_llm.append(FakeClient([OFFER_DRAFT]))
    r = client.post("/api/pitches", headers=org_headers, json={"offer_id": saved.id})
    assert r.status_code == 200
    assert r.json()["contact"] is None
