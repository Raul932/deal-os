"""The contract draft (#131, Part A): built from the saved offer, its total the deal page's."""

import sqlite3
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.api.mocks import mock
from app.models.schemas import (
    ClientAnswerRequest,
    CreatorEdit,
    DealTerms,
    DeliverableFormat,
    InternalAsset,
    Offer,
    OfferPatch,
    OfferTier,
    Organization,
    SharedDeliverable,
    Slot,
    TermLine,
)
from app.services.contract import contract_draft, exclusivity_line
from app.services.offers import answer_offer, get_offer, get_shared_offer, save_offer, update_offer
from app.services.orgs import create_org
from tests.test_offers import packaged_offer, sample_offer
from tests.test_vault import add_production, add_slot

NOW = datetime(2026, 12, 12, 15, 20, tzinfo=UTC)


def _saved(conn: sqlite3.Connection, org: Organization, offer: Offer) -> Offer:
    saved = get_offer(conn, org.id, save_offer(conn, org.id, offer).id)
    assert saved is not None
    return saved


def test_total_equals_the_deal_total_with_deliverables_and_terms(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """A4: a package edit and 3 months of exclusivity; the draft's total is the deal page's."""
    saved = _saved(conn, org, packaged_offer())
    package: dict[DeliverableFormat, int] = {"youtube_integration": 1, "youtube_short": 1}
    patch = OfferPatch(
        edits={1: CreatorEdit(included=True, deliverables=package)},
        terms=DealTerms(exclusivity="3_months"),
    )
    offer = update_offer(conn, org.id, saved.id, patch, NOW)
    assert offer is not None and offer.current_total is not None
    draft = contract_draft(offer, "Test Org")
    assert draft.total_eur == offer.current_total == 10237.5  # (4375 + 3500) × 1.3
    assert [(c.name, c.price_eur) for c in draft.creators] == [
        ("Alpha", 5687.5),
        ("Bravo", 4550.0),
    ]
    assert draft.creators[0].deliverables == [
        SharedDeliverable(format="youtube_integration", quantity=1),
        SharedDeliverable(format="youtube_short", quantity=1),
    ]
    assert draft.term_lines == [TermLine(label="Exclusivity, 3 months", factor=1.3)]
    assert draft.exclusivity_line == (
        "Exclusivity: 3 months. The creators take no paid work for Coca-Cola in this period."
    )
    assert (draft.offer_id, draft.organization, draft.brand) == (offer.id, "Test Org", "Pepsi")
    assert draft.saved_at == NOW  # the last save
    assert draft.extras == [] and draft.answer is None


def test_no_exclusivity_gives_the_cooldown_line(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer = _saved(conn, org, sample_offer())
    draft = contract_draft(offer, "Test Org")
    assert draft.exclusivity_line == "No paid work for Coca-Cola in the 60 days before publication."
    assert draft.term_lines == []
    assert draft.saved_at == offer.created_at  # never saved since the run
    assert draft.total_eur == offer.current_total == 2500.0
    two = offer.model_copy(update={"competitors": ["Coca-Cola", "Fanta"], "cooldown_days": 30})
    assert exclusivity_line(two) == (
        "No paid work for Coca-Cola and Fanta in the 30 days before publication."
    )
    assert exclusivity_line(offer.model_copy(update={"competitors": []})) is None


def test_brief_timeline_and_mandatory_messages(conn: sqlite3.Connection, org: Organization) -> None:
    base = sample_offer()
    brief = base.parsed_brief.model_copy(
        update={
            "timeline": "January–February 2027",
            "mandatory_messages": ["Pepsi Max: gust maxim, zero zahăr"],
        }
    )
    offer = _saved(conn, org, base.model_copy(update={"parsed_brief": brief}))
    draft = contract_draft(offer, "Test Org")
    assert draft.timeline == "January–February 2027"
    assert draft.mandatory_messages == ["Pepsi Max: gust maxim, zero zahăr"]


def _shown_cents(conn: sqlite3.Connection, token: str, tier: str = "tier1") -> int:
    """The total the client's page shows, in cents."""
    shared = get_shared_offer(conn, token)
    assert shared is not None
    return round((shared.tier2_total_eur if tier == "tier2" else shared.tier1_total_eur) * 100)


def _with_tier2(conn: sqlite3.Connection, org: Organization) -> Offer:
    """A Tier 2 whose slot is in the organization's Vault, so it is still the deal's to sell."""
    slot_id = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks")
    slot = mock("slot", Slot).model_copy(
        update={"id": slot_id, "value_eur": 15000.0, "previews": []}
    )
    event = InternalAsset(
        id="event-1",
        kind="owned_event",
        name="Summer gig",
        description="Main stage",
        price_eur=5000.0,
    )
    tier2 = OfferTier(creators=[], slots=[slot], internal_assets=[event], total_eur=22500.0)
    return sample_offer().model_copy(update={"tier2": tier2})


def test_tier2_acceptance_lists_the_extras_at_the_tier2_total(
    conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, _with_tier2(conn, org))
    body = ClientAnswerRequest(
        kind="accepted",
        name="Maria Enache",
        tier="tier2",
        shown_total_cents=_shown_cents(conn, saved.share_token, "tier2"),
    )
    assert answer_offer(conn, saved.share_token, body, NOW) is not None
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    draft = contract_draft(offer, "Test Org")
    assert [(e.label, e.detail, e.price_eur) for e in draft.extras] == [
        ("Weekend la mare · scene 2", "INT. MAȘINĂ — ZI · prop placement", 15000.0),
        ("Summer gig", "Main stage", 5000.0),
    ]
    assert draft.total_eur == 22500.0  # €2,500 + €15,000 + €5,000
    assert draft.answer is not None and draft.answer.tier == "tier2"
    assert draft.answer.total_eur == draft.total_eur


def test_creators_only_acceptance_keeps_the_tier1_total(
    conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, _with_tier2(conn, org))
    body = ClientAnswerRequest(
        kind="accepted",
        name="Maria Enache",
        note="Start in January.",
        shown_total_cents=_shown_cents(conn, saved.share_token),
    )
    assert answer_offer(conn, saved.share_token, body, NOW) is not None
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    draft = contract_draft(offer, "Test Org")
    assert draft.extras == []
    assert draft.total_eur == offer.current_total == 2500.0
    assert draft.answer is not None
    assert (draft.answer.name, draft.answer.note, draft.answer.tier, draft.answer.at) == (
        "Maria Enache",
        "Start in January.",
        "tier1",
        NOW,
    )


def test_contract_route_and_another_organization(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = client.get(f"/api/offers/{saved.id}/contract", headers=org_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["organization"], body["brand"], body["total_eur"]) == ("Test Org", "Pepsi", 2500.0)
    deal = client.get(f"/api/offers/{saved.id}", headers=org_headers).json()
    assert body["total_eur"] == deal["current_total"]
    other = create_org(conn, "Other Org")
    elsewhere = client.get(f"/api/offers/{saved.id}/contract", headers={"X-Org-Id": str(other.id)})
    assert elsewhere.status_code == 404
    unknown = client.get(f"/api/offers/{saved.id + 1}/contract", headers=org_headers)
    assert unknown.status_code == 404
