"""The client link: `GET /api/share/{token}` (#128)."""

import sqlite3
import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api.mocks import mock
from app.models.db import connect
from app.models.schemas import (
    CreatorCreate,
    CreatorEdit,
    DealTerms,
    InternalAsset,
    Offer,
    OfferPatch,
    OfferTier,
    Organization,
    Slot,
    SlotPreview,
)
from app.services import offers as offers_service
from app.services.offers import EditError, save_offer, shared_offer, update_offer
from app.services.orgs import add_creator
from tests.test_offers import packaged_offer, reach_offer, sample_offer, tiered_offer


def _two_included() -> Offer:
    """Alpha and Bravo both included (€2,500 + €2,000), Selly excluded as a hard block."""
    offer = sample_offer()
    alpha, bravo = offer.tier1.creators
    tier1 = OfferTier(
        creators=[alpha, bravo.model_copy(update={"included": True})],
        slots=[],
        internal_assets=[],
        total_eur=4500.0,
    )
    return offer.model_copy(update={"tier1": tier1})


def test_the_token_opens_the_client_view_without_the_header(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = client.get(f"/api/share/{saved.share_token}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["organization"], body["brand"]) == ("Test Org", "Pepsi")
    assert [c["name"] for c in body["creators"]] == ["Alpha"]
    assert body["tier1_total_eur"] == 2500.0
    assert body["competitors"] == ["Coca-Cola"] and body["cooldown_days"] == 60
    for hidden in ('"findings"', '"score_parts"', '"match_score"', "Selly", "Bravo"):
        assert hidden not in r.text, hidden


def test_saved_edits_change_the_client_view(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, _two_included())
    before = client.get(f"/api/share/{saved.share_token}").json()
    assert [c["name"] for c in before["creators"]] == ["Alpha", "Bravo"]
    patch = client.patch(
        f"/api/offers/{saved.id}", headers=org_headers, json={"edits": {"1": {"included": False}}}
    )
    assert patch.status_code == 200, patch.text
    after = client.get(f"/api/share/{saved.share_token}").json()
    assert len(after["creators"]) == len(before["creators"]) - 1
    assert [c["name"] for c in after["creators"]] == ["Bravo"]
    [row] = client.get("/api/offers", headers=org_headers).json()
    assert after["tier1_total_eur"] == row["total_eur"] == 2000.0


def test_a_saved_cpm_reaches_the_client_price(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    body = {"edits": {"1": {"included": True, "cpm_eur": 35}}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).is_success
    shared = client.get(f"/api/share/{saved.share_token}").json()
    assert shared["creators"][0]["price_eur"] == 3500.0  # 100,000 views at €35
    assert shared["tier1_total_eur"] == 3500.0


def test_unknown_and_empty_tokens(client: TestClient, conn: sqlite3.Connection) -> None:
    unknown = client.get("/api/share/no-such-token")
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "Unknown share link"
    assert client.get("/api/share/").status_code == 404


def test_tier2_shows_the_brand_preview_and_adds_up() -> None:
    slot = mock("slot", Slot).model_copy(
        update={
            "value_eur": 15000.0,
            "previews": [
                SlotPreview(
                    slot_id=1, brand="Coca-Cola", variant="hero", image_url="https://example.com/c"
                ),
                SlotPreview(
                    slot_id=1, brand="PEPSI", variant="subtle", image_url="https://example.com/p"
                ),
            ],
        }
    )
    event = InternalAsset(
        id="event-1", kind="owned_event", name="Summer gig", description="", price_eur=5000.0
    )
    offer = sample_offer().model_copy(
        update={
            "tier2": OfferTier(
                creators=[], slots=[slot], internal_assets=[event], total_eur=22500.0
            )
        }
    )
    shared = shared_offer(offer, "Test Org")
    assert [s.preview_url for s in shared.slots] == ["https://example.com/p"]
    assert shared.internal_assets == [event]
    assert shared.tier2_total_eur == 22500.0  # €2,500 + €15,000 + €5,000


def test_the_client_view_carries_no_internal_signals(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = client.get(f"/api/share/{saved.share_token}")
    assert r.status_code == 200, r.text
    for internal in ('"sentiment"', '"confidence"', '"verified_via"', '"quoted_snippet_id"'):
        assert internal not in r.text, internal


def test_the_internal_signals_are_dropped_from_an_offer_that_has_them() -> None:
    offer = mock("offer", Offer)  # its creators carry sentiment, confidence and concepts
    internal = offer.model_dump_json()
    assert '"sentiment":0.64' in internal and '"quoted_snippet_id"' in internal
    text = shared_offer(offer, "Org").model_dump_json()
    for key in ("sentiment", "confidence", "verified_via", "quoted_snippet_id"):
        assert f'"{key}"' not in text, key


def test_client_view_lists_the_deliverables(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, packaged_offer())
    before = client.get(f"/api/share/{saved.share_token}").json()
    assert before["creators"][0]["deliverables"] == [
        {"format": "youtube_integration", "quantity": 1}
    ]
    package = {"youtube_integration": 1, "youtube_short": 1}
    body = {"edits": {"1": {"included": True, "deliverables": package}}}
    patch = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
    assert patch.status_code == 200, patch.text
    after = client.get(f"/api/share/{saved.share_token}").json()
    alpha = after["creators"][0]
    assert alpha["deliverables"] == [
        {"format": "youtube_integration", "quantity": 1},
        {"format": "youtube_short", "quantity": 1},
    ]
    assert alpha["price_eur"] == 4375.0
    [row] = client.get("/api/offers", headers=org_headers).json()
    assert after["tier1_total_eur"] == row["total_eur"] == patch.json()["current_total"] == 7875.0


def test_slot_and_asset_keep_their_price() -> None:
    """A term multiplies the creators only: Tier 2 = the terms-priced Tier 1 + the unchanged
    slot and owned event."""
    slot = mock("slot", Slot).model_copy(update={"value_eur": 15000.0, "previews": []})
    event = InternalAsset(
        id="event-1", kind="owned_event", name="Summer gig", description="", price_eur=5000.0
    )
    offer = sample_offer().model_copy(
        update={
            "tier2": OfferTier(
                creators=[], slots=[slot], internal_assets=[event], total_eur=22500.0
            ),
            "terms": DealTerms(exclusivity="3_months"),
        }
    )
    shared = shared_offer(offer, "Test Org")
    assert shared.tier1_total_eur == 3250.0  # €2,500 × 1.3
    assert [s.value_eur for s in shared.slots] == [15000.0]
    assert [a.price_eur for a in shared.internal_assets] == [5000.0]
    assert shared.tier2_total_eur == 23250.0  # €3,250 + €15,000 + €5,000


def test_client_view_carries_the_reach(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """F1, F4: the client link's projected views and CPM equal the deal page's and the list's."""
    saved = save_offer(conn, org.id, reach_offer())
    shared = client.get(f"/api/share/{saved.share_token}").json()
    assert (shared["projected_views"], shared["cpm_eur"]) == (140_000, 27.86)
    offer = client.get(f"/api/offers/{saved.id}", headers=org_headers).json()
    assert offer["reach"] == {"projected_views": 140_000, "cpm_eur": 27.86, "high_cpm_ratio": 3.0}
    [row] = client.get("/api/offers", headers=org_headers).json()
    assert (row["projected_views"], row["cpm_eur"]) == (140_000, 27.86)
    body = {"edits": {"2": {"included": False}}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).is_success
    after = client.get(f"/api/share/{saved.share_token}").json()
    assert (after["projected_views"], after["cpm_eur"]) == (100_000, 35.0)


def test_client_view_lists_only_set_terms(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, packaged_offer())
    assert client.get(f"/api/share/{saved.share_token}").json()["term_lines"] == []
    body = {"terms": {"exclusivity": "3_months", "usage_rights": False, "peak_season": True}}
    patch = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
    assert patch.status_code == 200, patch.text
    after = client.get(f"/api/share/{saved.share_token}").json()
    assert after["term_lines"] == [
        {"label": "Exclusivity, 3 months", "factor": 1.3},
        {"label": "Peak season", "factor": 1.2},
    ]
    assert [c["price_eur"] for c in after["creators"]] == [5460.0, 5460.0]  # 3500 × 1.56
    [row] = client.get("/api/offers", headers=org_headers).json()
    assert after["tier1_total_eur"] == row["total_eur"] == patch.json()["current_total"] == 10920.0
    unknown = {"terms": {"exclusivity": "12_months"}}
    bad = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=unknown)
    assert bad.status_code == 422, bad.text


# --- The client answers on the link (#131, Part A) ------------------------------------------


def _answer(client: TestClient, token: str, **body: object) -> httpx2.Response:
    return client.post(f"/api/share/{token}/answer", json=body)


def _shown_cents(client: TestClient, token: str, tier: object = "tier1") -> int:
    """The total the client's page shows, in cents (what the answer form sends back)."""
    r = client.get(f"/api/share/{token}")
    if not r.is_success:
        return 0
    shared = r.json()
    return round(shared["tier2_total_eur" if tier == "tier2" else "tier1_total_eur"] * 100)


def _accept(client: TestClient, token: str, **extra: object) -> httpx2.Response:
    body: dict[str, object] = {"kind": "accepted", "name": "Maria Enache", **extra}
    body.setdefault("shown_total_cents", _shown_cents(client, token, body.get("tier")))
    return client.post(f"/api/share/{token}/answer", json=body)


def _deal(client: TestClient, offer_id: int, headers: dict[str, str]) -> dict[str, Any]:
    r = client.get(f"/api/offers/{offer_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_accept_without_the_header_sets_won(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """A1: no X-Org-Id; the deal reads Won and its activity ends with the accept."""
    saved = save_offer(conn, org.id, sample_offer())
    r = _accept(client, saved.share_token, note="Please start in January.")
    assert r.status_code == 200, r.text
    shared = r.json()
    assert shared["can_answer"] is False
    assert shared["answer"]["kind"] == "accepted"
    assert (shared["answer"]["name"], shared["answer"]["note"]) == (
        "Maria Enache",
        "Please start in January.",
    )
    assert (shared["answer"]["tier"], shared["answer"]["total_eur"]) == ("tier1", 2500.0)
    deal = _deal(client, saved.id, org_headers)
    assert deal["status"] == "won"
    assert deal["answer"] == shared["answer"]
    events = deal["events"]
    assert [e["kind"] for e in events][-2:] == ["status", "client"]
    assert events[-2]["detail"] == "Status set to Won"
    assert events[-1]["detail"] == (
        "Accepted by Maria Enache · Creators only · €2,500.00: “Please start in January.”"
    )
    assert events[-1]["at"] == shared["answer"]["at"]


def test_unknown_token_is_404(client: TestClient, conn: sqlite3.Connection) -> None:
    r = _accept(client, "no-such-token")
    assert r.status_code == 404
    assert r.json()["detail"] == "Unknown share link"


def test_ask_for_changes_keeps_the_status(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """A2: the note reaches the activity; the status stays as it was."""
    saved = save_offer(conn, org.id, sample_offer())
    sent = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"status": "sent"})
    assert sent.status_code == 200, sent.text
    r = _answer(
        client, saved.share_token, kind="changes", name="  Maria Enache ", note="Swap the Short."
    )
    assert r.status_code == 200, r.text
    deal = _deal(client, saved.id, org_headers)
    assert deal["status"] == "sent"
    assert deal["answer"]["kind"] == "changes"
    assert (deal["answer"]["tier"], deal["answer"]["total_eur"]) == (None, None)
    last = deal["events"][-1]
    assert (last["kind"], last["detail"]) == (
        "client",
        "Changes asked by Maria Enache: “Swap the Short.”",
    )


def test_answered_link_shows_the_answer_and_is_closed(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    """A3: the link shows the answer and takes no other."""
    saved = save_offer(conn, org.id, sample_offer())
    before = client.get(f"/api/share/{saved.share_token}").json()
    assert (before["can_answer"], before["answer"], before["has_tier2"]) == (True, None, False)
    assert _answer(client, saved.share_token, kind="changes", name="Maria").is_success
    after = client.get(f"/api/share/{saved.share_token}").json()
    assert after["can_answer"] is False
    assert after["answer"]["kind"] == "changes" and after["answer"]["note"] is None


def test_second_answer_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """Review Focus 2: a second answer changes nothing: status, events and answer."""
    saved = save_offer(conn, org.id, sample_offer())
    assert _accept(client, saved.share_token).is_success
    first = _deal(client, saved.id, org_headers)
    for body in (
        {"kind": "accepted", "name": "Someone Else", "shown_total_cents": 250000},
        {"kind": "changes", "name": "Someone Else", "note": "Cheaper?"},
    ):
        r = client.post(f"/api/share/{saved.share_token}/answer", json=body)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == "This offer was already answered"
    after = _deal(client, saved.id, org_headers)
    assert (after["status"], after["events"], after["answer"]) == (
        first["status"],
        first["events"],
        first["answer"],
    )


def test_accept_refused_without_creators(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """Review Focus 2: an accept on an offer with no included creator saves nothing."""
    saved = save_offer(conn, org.id, sample_offer())
    body = {"edits": {"1": {"included": False}}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).is_success
    assert client.get(f"/api/share/{saved.share_token}").json()["can_answer"] is False
    before = _deal(client, saved.id, org_headers)
    r = _accept(client, saved.share_token)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "This offer has no creator to accept"
    after = _deal(client, saved.id, org_headers)
    assert (after["status"], after["answer"], after["events"]) == ("draft", None, before["events"])


def test_lost_or_archived_deal_takes_no_answer(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    lost = save_offer(conn, org.id, sample_offer())
    patch = client.patch(f"/api/offers/{lost.id}", headers=org_headers, json={"status": "lost"})
    assert patch.is_success
    assert _accept(client, lost.share_token).status_code == 409
    archived = save_offer(conn, org.id, sample_offer().model_copy(update={"brand": "Fanta"}))
    body = {"archived": True}
    assert client.patch(f"/api/offers/{archived.id}", headers=org_headers, json=body).is_success
    r = _accept(client, archived.share_token)
    assert r.status_code == 409 and r.json()["detail"] == "This offer can no longer be answered"


def test_answer_needs_a_name_and_a_known_kind(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    for body in (
        {"kind": "accepted", "name": "   "},
        {"kind": "accepted"},
        {"kind": "accepted", "name": "Maria"},
        {"kind": "maybe", "name": "Maria"},
        {"kind": "accepted", "name": "Maria", "price": 1},
        {"kind": "changes", "name": "Maria", "note": "x" * 1001},
    ):
        r = client.post(f"/api/share/{saved.share_token}/answer", json=body)
        assert r.status_code == 422, (body, r.text)
    assert client.get(f"/api/share/{saved.share_token}").json()["can_answer"] is True


def test_accept_of_a_total_the_rep_changed_is_409(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """I2: the client opened €2,500; the rep then saved a term. The accept is refused, nothing
    is saved, and a reload (the new total) accepts."""
    saved = save_offer(conn, org.id, sample_offer())
    shown = _shown_cents(client, saved.share_token)
    assert shown == 250000
    terms = {"terms": {"exclusivity": "3_months"}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=terms).is_success
    before = _deal(client, saved.id, org_headers)
    r = _accept(client, saved.share_token, shown_total_cents=shown)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "The offer changed since you opened it. Please reload."
    after = _deal(client, saved.id, org_headers)
    assert (after["status"], after["answer"], after["events"]) == (
        before["status"],
        None,
        before["events"],
    )
    again = _accept(client, saved.share_token)
    assert again.status_code == 200, again.text
    assert again.json()["answer"]["total_eur"] > 2500.0


def test_accept_of_the_unchanged_total_is_priced_at_it(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = _accept(client, saved.share_token, shown_total_cents=250000)
    assert r.status_code == 200, r.text
    assert r.json()["answer"]["total_eur"] == 2500.0


def test_tier2_accept_needs_tier2_extras(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = _accept(client, saved.share_token, tier="tier2")
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "This offer has no Tier 2 extras to accept"
    deal = _deal(client, saved.id, org_headers)
    assert (deal["status"], deal["answer"]) == ("draft", None)


def test_tier2_accept_takes_the_tier2_total(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    event = InternalAsset(
        id="event-1", kind="owned_event", name="Summer gig", description="", price_eur=5000.0
    )
    offer = sample_offer().model_copy(
        update={
            "tier2": OfferTier(creators=[], slots=[], internal_assets=[event], total_eur=7500.0)
        }
    )
    saved = save_offer(conn, org.id, offer)
    assert client.get(f"/api/share/{saved.share_token}").json()["has_tier2"] is True
    r = _accept(client, saved.share_token, tier="tier2")
    assert r.status_code == 200, r.text
    assert (r.json()["answer"]["tier"], r.json()["answer"]["total_eur"]) == ("tier2", 7500.0)
    last = _deal(client, saved.id, org_headers)["events"][-1]
    assert last["detail"] == "Accepted by Maria Enache · Creators and Tier 2 extras · €7,500.00"


def test_a_save_after_changes_reopens_the_link(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, _two_included())
    assert _answer(client, saved.share_token, kind="changes", name="Maria").is_success
    # A status change is not a new version: the link stays closed.
    status = {"status": "sent"}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=status).is_success
    assert client.get(f"/api/share/{saved.share_token}").json()["can_answer"] is False
    body = {"edits": {"2": {"included": False}}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).is_success
    reopened = client.get(f"/api/share/{saved.share_token}").json()
    assert (reopened["can_answer"], reopened["answer"]) == (True, None)
    assert _accept(client, saved.share_token).is_success
    # New terms reopen it too.
    other = save_offer(conn, org.id, sample_offer().model_copy(update={"brand": "Fanta"}))
    assert _answer(client, other.share_token, kind="changes", name="Maria").is_success
    terms = {"terms": {"exclusivity": "3_months"}}
    assert client.patch(f"/api/offers/{other.id}", headers=org_headers, json=terms).is_success
    assert client.get(f"/api/share/{other.share_token}").json()["can_answer"] is True


def test_won_deal_refuses_edits_and_terms(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """A Won deal is locked: 422, nothing saved, whether the client or the rep set it Won."""
    saved = save_offer(conn, org.id, _two_included())
    assert _accept(client, saved.share_token).is_success
    before = _deal(client, saved.id, org_headers)
    for body in (
        {"edits": {"2": {"included": False}}},
        {"terms": {"exclusivity": "3_months"}},
        {"status": "won", "edits": {"2": {"included": False}}},
    ):
        r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == (
            "The deal is Won: set the status back to Sent or Draft to change it"
        )
    after = _deal(client, saved.id, org_headers)
    assert (after["edits"], after["terms"], after["events"], after["current_total"]) == (
        before["edits"],
        before["terms"],
        before["events"],
        before["current_total"],
    )
    # The same edits as saved change nothing, so they are not refused.
    same: dict[str, Any] = {"edits": {}, "terms": before["terms"]}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=same).is_success
    rep = save_offer(conn, org.id, sample_offer().model_copy(update={"brand": "Fanta"}))
    won = {"status": "won"}
    assert client.patch(f"/api/offers/{rep.id}", headers=org_headers, json=won).is_success
    terms = {"terms": {"peak_season": True}}
    r = client.patch(f"/api/offers/{rep.id}", headers=org_headers, json=terms)
    assert r.status_code == 422, r.text


def test_leaving_won_clears_the_acceptance(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, _two_included())
    assert _accept(client, saved.share_token).is_success
    back = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"status": "sent"})
    assert back.status_code == 200, back.text
    assert (back.json()["status"], back.json()["answer"]) == ("sent", None)
    shared = client.get(f"/api/share/{saved.share_token}").json()
    assert (shared["can_answer"], shared["answer"]) == (True, None)
    # Unlocked: an edit saves again, and the client can accept the new version.
    body = {"edits": {"2": {"included": False}}}
    assert client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).is_success
    again = _accept(client, saved.share_token)
    assert again.status_code == 200, again.text
    assert again.json()["answer"]["total_eur"] == 2500.0


NOW = datetime(2026, 12, 12, 15, 20, tzinfo=UTC)


def test_a_rep_save_racing_an_accept_cannot_edit_the_won_deal(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """S1: the Won check runs inside the write lock. A client accept holds the lock and commits
    Won while the rep's save waits; the save then reads Won and is refused, nothing written."""
    saved = save_offer(conn, org.id, _two_included())
    patch = OfferPatch(edits={2: CreatorEdit(included=False)})
    outcome: list[object] = []

    def rep_save() -> None:
        try:
            outcome.append(update_offer(conn, org.id, saved.id, patch, NOW))
        except EditError as error:
            outcome.append(error)

    client_conn = connect()
    try:
        client_conn.execute("BEGIN IMMEDIATE")
        saver = threading.Thread(target=rep_save)
        saver.start()
        time.sleep(0.3)
        client_conn.execute("UPDATE offers SET status = 'won' WHERE id = ?", (saved.id,))
        client_conn.commit()
        saver.join(timeout=10)
    finally:
        client_conn.close()
    assert len(outcome) == 1 and isinstance(outcome[0], EditError)
    row = conn.execute("SELECT edits_json, status FROM offers WHERE id = ?", (saved.id,)).fetchone()
    assert (row["edits_json"], row["status"]) == ("{}", "won")


# --- Funnel roles (#131, Part G) -------------------------------------------------------------


def _no_lost_slots(conn: sqlite3.Connection, org_id: int, offer: Offer) -> set[int]:
    return set()


def test_client_view_carries_the_roles_and_the_stage(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """G3: the client link shows each line's role next to the brief's stage."""
    monkeypatch.setattr(offers_service, "_unavailable_slots", _no_lost_slots)
    offer = tiered_offer()
    brief = offer.parsed_brief.model_copy(update={"objective_stage": "awareness"})
    saved = save_offer(conn, org.id, offer.model_copy(update={"parsed_brief": brief}))
    r = client.get(f"/api/share/{saved.share_token}")
    assert r.status_code == 200, r.text
    shared = r.json()
    assert shared["objective_stage"] == "awareness"
    assert [(c["name"], c["role"]) for c in shared["creators"]] == [
        ("Alpha", "consideration"),
        ("Bravo", "awareness"),
    ]
    assert [s["role"] for s in shared["slots"]] == ["consideration"]
    assert [a["role"] for a in shared["internal_assets"]] == ["awareness"]


def test_old_client_link_gets_roles_from_the_database(
    client: TestClient, conn: sqlite3.Connection, org: Organization
) -> None:
    """An offer saved before Part B: the creator's role comes from its handles, and the stage
    is not set."""
    from tests.test_platforms import _posts  # pyright: ignore[reportPrivateUsage]

    tok = add_creator(conn, org.id, CreatorCreate(name="Tok", tiktok_handle="@tok"))[0].id
    _posts(conn, tok, "tiktok", [1, 2])
    base = sample_offer()
    alpha, bravo = base.tier1.creators
    tier1 = base.tier1.model_copy(
        update={"creators": [alpha.model_copy(update={"creator_id": tok}), bravo]}
    )
    saved = save_offer(conn, org.id, base.model_copy(update={"tier1": tier1}))
    shared = client.get(f"/api/share/{saved.share_token}").json()
    assert [(c["name"], c["role"]) for c in shared["creators"]] == [("Alpha", "awareness")]
    assert shared["objective_stage"] is None


# --- Tracked links and promo codes (#131, Part C) --------------------------------------------


def test_client_view_carries_the_code_and_the_link_once_won(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """C1, S3: codes and links reach the client only on a Won deal; the deal page has them
    from the start."""
    saved = save_offer(conn, org.id, _two_included())
    r = client.patch(
        f"/api/offers/{saved.id}",
        headers=org_headers,
        json={"landing_url": "https://www.pepsi.ro/zero"},
    )
    assert r.status_code == 200, r.text
    for status in ("sent", "draft"):
        r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"status": status})
        assert r.status_code == 200, r.text
        before = client.get(f"/api/share/{saved.share_token}").json()
        assert [(c["name"], c["code"], c["link"]) for c in before["creators"]] == [
            ("Alpha", None, None),
            ("Bravo", None, None),
        ]
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"status": "won"})
    assert r.status_code == 200, r.text
    after = client.get(f"/api/share/{saved.share_token}").json()
    campaign = f"utm_medium=creator&utm_campaign=pepsi-{saved.id}"
    assert [(c["code"], c["link"]) for c in after["creators"]] == [
        (f"ALPHA{saved.id}", f"https://www.pepsi.ro/zero?utm_source=alpha&{campaign}"),
        (f"BRAVO{saved.id}", f"https://www.pepsi.ro/zero?utm_source=bravo&{campaign}"),
    ]
    deal = _deal(client, saved.id, org_headers)
    assert [(t["code"], t["link"]) for t in deal["tracking"]] == [
        (c["code"], c["link"]) for c in after["creators"]
    ]
