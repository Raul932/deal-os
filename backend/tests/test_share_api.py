"""The client link: `GET /api/share/{token}` (#128)."""

import sqlite3

from fastapi.testclient import TestClient

from app.api.mocks import mock
from app.models.schemas import (
    DealTerms,
    InternalAsset,
    Offer,
    OfferTier,
    Organization,
    Slot,
    SlotPreview,
)
from app.services.offers import save_offer, shared_offer
from tests.test_offers import packaged_offer, reach_offer, sample_offer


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
