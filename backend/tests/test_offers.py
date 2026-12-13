"""The offer store and `GET /api/offers/{id}` (#11, AC 2 and AC 5)."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.mocks import mock
from app.config import load_pricing
from app.models.db import create_tables
from app.models.schemas import (
    CreatorCreate,
    CreatorEdit,
    DealTerms,
    Deliverable,
    DeliverableFormat,
    Exposure,
    Finding,
    FormatOption,
    InternalAsset,
    LineRoles,
    Offer,
    OfferCreator,
    OfferPatch,
    OfferReach,
    OfferTier,
    Organization,
    ParsedBrief,
    PriceBuild,
    PricingMode,
    ScoreParts,
    Severity,
    SharedDeliverable,
    Slot,
    TermLine,
)
from app.services.offers import (
    EditError,
    current_creators,
    current_price,
    current_total,
    find_radar_offer,
    get_offer,
    line_roles,
    list_offers,
    normalize_edits,
    reach_of,
    save_offer,
    shared_offer,
    update_offer,
)
from app.services.orgs import add_creator, create_org

NOW = datetime(2026, 12, 12, 21, 0, tzinfo=UTC)

EMPTY_TIER = OfferTier(creators=[], slots=[], internal_assets=[], total_eur=0)


def _creator(
    creator_id: int,
    name: str,
    price: float,
    *,
    included: bool,
    severity: Severity = "clean",
    findings: list[Finding] | None = None,
    price_build: PriceBuild | None = None,
    pricing_mode: PricingMode = "cpm",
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
        pricing_mode=pricing_mode,
        price_build=price_build,
    )


BETTING_BUILD = PriceBuild(
    mode="premium",
    base_eur=4000,
    category="betting",
    category_factor=1.8,
    factor_source="org",
    partner_factor=0.9,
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
    assert {"status", "edits_json", "updated_at", "archived_at", "terms_json", "answer_json"} <= (
        columns
    )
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


# --- Saved edits, history and events (#123) ---------------------------------------------


def _editable_offer() -> Offer:
    """Alpha (CPM, €3,000), Bravo (base fee, €6,480), Hardy (hard-blocked in Tier 1), Old (an
    offer saved before #117: premium mode with no build), and Selly excluded."""
    base = sample_offer()
    creators = [
        _creator(1, "Alpha", 3000.0, included=True),
        _creator(
            2, "Bravo", 6480.0, included=True, price_build=BETTING_BUILD, pricing_mode="premium"
        ),
        _creator(3, "Hardy", 1000.0, included=False, severity="hard_block"),
        _creator(4, "Old", 2000.0, included=False, pricing_mode="premium"),
    ]
    return base.model_copy(
        update={
            "tier1": OfferTier(creators=creators, slots=[], internal_assets=[], total_eur=9480.0),
            "excluded": [_creator(9, "Selly", 3000.0, included=False, severity="hard_block")],
        }
    )


def test_cpm_edit_prices_like_creator_price() -> None:
    c = _creator(1, "Alpha", 3000.0, included=True)
    assert c.median_views_10 == 100_000 and c.cpm_eur == 30
    assert current_price(c, CreatorEdit(included=True, cpm_eur=35)) == 3500.0
    assert current_price(c, CreatorEdit(included=True, cpm_eur=30)) == 3000.0


def test_fee_edit_keeps_the_run_multipliers() -> None:
    c = _creator(
        2, "Bravo", 6480.0, included=True, price_build=BETTING_BUILD, pricing_mode="premium"
    )
    assert current_price(c, CreatorEdit(included=True, fee_eur=5000)) == 8100.0


def test_current_total_sums_included_after_edits() -> None:
    offer = sample_offer().model_copy(
        update={
            "tier1": OfferTier(
                creators=[
                    _creator(1, "Alpha", 3000.0, included=True),
                    _creator(2, "Bravo", 2000.0, included=True),
                ],
                slots=[],
                internal_assets=[],
                total_eur=5000.0,
            )
        }
    )
    assert current_total(offer) == 5000.0
    edited = offer.model_copy(update={"edits": {2: CreatorEdit(included=False)}})
    assert current_total(edited) == 3000.0


@pytest.mark.parametrize(
    ("edits", "expected"),
    [
        pytest.param({1: CreatorEdit(included=True)}, {}, id="untouched"),
        pytest.param({1: CreatorEdit(included=True, cpm_eur=30)}, {}, id="run-cpm"),
        pytest.param({2: CreatorEdit(included=True, fee_eur=4000)}, {}, id="run-fee"),
        pytest.param({3: CreatorEdit(included=True)}, None, id="hard-blocked"),
        pytest.param({9: CreatorEdit(included=True)}, None, id="excluded"),
        pytest.param({99: CreatorEdit(included=True)}, None, id="unknown"),
        pytest.param({1: CreatorEdit(included=True, fee_eur=5000)}, None, id="fee-on-cpm"),
        pytest.param({2: CreatorEdit(included=True, cpm_eur=35)}, None, id="cpm-on-premium"),
        pytest.param(
            {1: CreatorEdit(included=True, cpm_eur=35, fee_eur=5000)}, None, id="both-prices"
        ),
        pytest.param(
            {4: CreatorEdit(included=True, cpm_eur=35)},
            {4: CreatorEdit(included=True, cpm_eur=35)},
            id="old-premium-takes-cpm",
        ),
        pytest.param({4: CreatorEdit(included=True, fee_eur=5000)}, None, id="old-premium-no-fee"),
    ],
)
def test_normalize_drops_untouched_and_rejects_bad(
    edits: dict[int, CreatorEdit], expected: dict[int, CreatorEdit] | None
) -> None:
    offer = _editable_offer()
    if expected is None:
        with pytest.raises(EditError):
            normalize_edits(offer, edits)
    else:
        assert normalize_edits(offer, edits) == expected


def _with_budget(offer: Offer, budget_eur: float | None) -> Offer:
    brief = offer.parsed_brief.model_copy(update={"budget_eur": budget_eur})
    return offer.model_copy(update={"parsed_brief": brief})


def test_same_brief_folds_and_budget_splits(conn: sqlite3.Connection, org: Organization) -> None:
    save_offer(conn, org.id, _with_budget(sample_offer(), 5000))
    older = save_offer(conn, org.id, sample_offer())
    newer = save_offer(conn, org.id, sample_offer())
    rows = list_offers(conn, org.id)
    assert len(rows) == 2
    assert rows[0].id == newer.id
    assert [run.id for run in rows[0].earlier_runs] == [older.id]
    assert rows[1].earlier_runs == []
    assert rows[1].budget_eur == 5000


def test_a_different_under18_limit_or_cooldown_is_another_brief(
    conn: sqlite3.Connection, org: Organization
) -> None:
    base = sample_offer()
    limited = base.model_copy(
        update={"parsed_brief": base.parsed_brief.model_copy(update={"max_under18_share": 0.1})}
    )
    save_offer(conn, org.id, base)
    save_offer(conn, org.id, limited)
    save_offer(conn, org.id, base.model_copy(update={"cooldown_days": 30}))
    rows = list_offers(conn, org.id)
    assert len(rows) == 3
    assert all(row.earlier_runs == [] for row in rows)


def test_a_different_creators_wanted_is_another_brief(
    conn: sqlite3.Connection, org: Organization
) -> None:
    base = sample_offer()
    wanting_five = base.model_copy(
        update={"parsed_brief": base.parsed_brief.model_copy(update={"creators_wanted": 5})}
    )
    save_offer(conn, org.id, base)
    save_offer(conn, org.id, wanting_five)
    save_offer(conn, org.id, base)  # a rerun of the first brief still folds with it
    rows = list_offers(conn, org.id)
    assert len(rows) == 2
    assert sorted(len(row.earlier_runs) for row in rows) == [0, 1]


def test_list_row_has_counts_and_total(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    [row] = list_offers(conn, org.id)
    assert (row.id, row.status, row.total_eur, row.budget_eur) == (saved.id, "draft", 2500.0, 4000)
    assert (row.included_count, row.blocked_count) == (1, 1)


def test_the_offer_carries_its_saved_total(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.current_total == 2500.0
    off = update_offer(
        conn, org.id, saved.id, OfferPatch(edits={2: CreatorEdit(included=True)}), NOW
    )
    assert off is not None and off.current_total == current_total(off) == 4500.0


def test_archive_hides_every_run_of_the_brief(conn: sqlite3.Connection, org: Organization) -> None:
    older = save_offer(conn, org.id, sample_offer())
    newer = save_offer(conn, org.id, sample_offer())
    offer = update_offer(conn, org.id, newer.id, OfferPatch(archived=True), NOW)
    assert offer is not None and offer.archived_at == NOW
    assert offer.events[-1].kind == "archived"
    assert list_offers(conn, org.id) == []
    archived = list_offers(conn, org.id, archived=True)
    assert [row.id for row in archived] == [newer.id, older.id]
    restored = update_offer(conn, org.id, older.id, OfferPatch(archived=False), NOW)
    assert restored is not None and restored.events[-1].detail == "Restored"
    assert [row.id for row in list_offers(conn, org.id)] == [newer.id]


def test_a_run_archived_alone_never_shows_live(conn: sqlite3.Connection, org: Organization) -> None:
    older = save_offer(conn, org.id, sample_offer())
    newer = save_offer(conn, org.id, sample_offer())
    conn.execute("UPDATE offers SET archived_at = ? WHERE id = ?", (NOW.isoformat(), newer.id))
    conn.commit()
    [row] = list_offers(conn, org.id)
    assert row.id == older.id
    assert row.earlier_runs == []


def test_update_records_events(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    edits = {1: CreatorEdit(included=True, cpm_eur=30)}
    edited = update_offer(conn, org.id, saved.id, OfferPatch(edits=edits), NOW)
    assert edited is not None
    assert edited.edits == edits
    assert edited.updated_at == NOW
    update_offer(conn, org.id, saved.id, OfferPatch(status="sent"), NOW)
    update_offer(conn, org.id, saved.id, OfferPatch(status="sent"), NOW)
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert [e.kind for e in offer.events] == ["built", "edited", "status"]
    detail = offer.events[1].detail
    assert detail.startswith("Saved: ") and detail.endswith("total €3,000.00")
    assert detail == "Saved: Alpha CPM €25.00 → €30.00 · total €3,000.00"
    assert offer.events[2].detail == "Status set to Sent"
    assert offer.status == "sent"
    row = conn.execute("SELECT total_eur FROM offers WHERE id = ?", (saved.id,)).fetchone()
    assert row["total_eur"] == 3000.0


def test_back_to_the_run_clears_the_edits(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    update_offer(conn, org.id, saved.id, OfferPatch(edits={2: CreatorEdit(included=True)}), NOW)
    offer = update_offer(conn, org.id, saved.id, OfferPatch(edits={}), NOW)
    assert offer is not None and offer.edits == {}
    assert offer.events[1].detail == "Saved: Bravo added · total €4,500.00"
    assert offer.events[2].detail == "Saved: back to the run's offer · total €2,500.00"


def test_a_bad_edit_saves_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    patch = OfferPatch(status="won", edits={3: CreatorEdit(included=True)})
    with pytest.raises(EditError):
        update_offer(conn, org.id, saved.id, patch, NOW)
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert (offer.status, offer.edits, len(offer.events)) == ("draft", {}, 1)


def test_old_offer_json_still_loads(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    tier1 = json.loads(saved.tier1.model_dump_json())
    for creator in tier1["creators"]:
        del creator["price_build"], creator["pricing_mode"]
    conn.execute("UPDATE offers SET tier1_json = ? WHERE id = ?", (json.dumps(tier1), saved.id))
    conn.commit()
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.status == "draft" and offer.edits == {}
    assert [e.kind for e in offer.events] == ["built"]
    assert offer.events[0].detail == "Offer built from a brief: 2 creators fit, 1 blocked"
    assert [row.id for row in list_offers(conn, org.id)] == [saved.id]


def test_slot_states_on_an_offer(conn: sqlite3.Connection, org: Organization) -> None:
    # test_holds imports this module, so its helpers are imported here, not at the top.
    from tests.test_holds import deal, one_slot, set_status

    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], brand="Pepsi")
    second = deal(conn, org.id, [slot], brand="Fanta")

    def states() -> tuple[str, str]:
        one, two = get_offer(conn, org.id, first), get_offer(conn, org.id, second)
        assert one is not None and two is not None
        return one.slot_states[slot], two.slot_states[slot]

    assert states() == ("available", "available")
    set_status(conn, org.id, first, "sent")
    assert states() == ("held_here", "held_elsewhere")
    set_status(conn, org.id, first, "won")
    assert states() == ("sold_here", "sold_elsewhere")
    conn.execute("UPDATE placement_slots SET status = 'approved' WHERE id = ?", (slot,))
    conn.commit()
    assert states() == ("gone", "gone")
    conn.execute("DELETE FROM placement_slots WHERE id = ?", (slot,))
    conn.commit()
    assert states() == ("gone", "gone")


def test_a_deal_that_no_longer_holds_its_slot_says_so(
    conn: sqlite3.Connection, org: Organization
) -> None:
    from datetime import UTC, datetime

    from app.services import holds
    from tests.test_holds import deal, one_slot, set_status

    def at(hour: int) -> datetime:
        return datetime(2026, 12, 12, hour, 0, tzinfo=UTC)

    def state(offer_id: int, slot: int) -> str:
        offer = get_offer(conn, org.id, offer_id)
        assert offer is not None
        return offer.slot_states[slot]

    # Released in the Vault: the Sent deal keeps its status but not the slot.
    slot = one_slot(conn, org.id)
    sent = deal(conn, org.id, [slot], "sent", brand="Pepsi")
    assert state(sent, slot) == "held_here"
    assert holds.release(conn, org.id, slot, sent, at(11))
    assert state(sent, slot) == "not_held"
    # A Draft deal never held it: still available.
    draft = deal(conn, org.id, [slot], brand="Fanta")
    assert state(draft, slot) == "available"
    # Another deal buying it is the more useful word.
    other = deal(conn, org.id, [slot], "won", brand="Mirinda", now=at(12))
    assert state(sent, slot) == "sold_elsewhere" and state(other, slot) == "sold_here"

    # A restored Won deal blocked by a later Sent deal.
    slot2 = one_slot(conn, org.id, "coffee")
    first = deal(conn, org.id, [slot2], "won", brand="Jacobs", now=at(9))
    assert update_offer(conn, org.id, first, OfferPatch(archived=True), at(10))
    assert state(first, slot2) == "not_held"  # archived
    deal(conn, org.id, [slot2], "sent", brand="Lavazza", now=at(11))
    assert update_offer(conn, org.id, first, OfferPatch(archived=False), at(12))
    assert state(first, slot2) == "not_held"  # restored, guarded
    set_status(conn, org.id, first, "lost", at(13))
    assert state(first, slot2) == "held_elsewhere"


def test_an_offer_saved_before_slot_states_gets_them(
    conn: sqlite3.Connection, org: Organization
) -> None:
    from tests.test_holds import deal, one_slot

    slot = one_slot(conn, org.id)
    offer_id = deal(conn, org.id, [slot])
    tier2 = json.loads(
        conn.execute("SELECT tier2_json FROM offers WHERE id = ?", (offer_id,)).fetchone()[0]
    )
    assert "slot_states" not in tier2
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None and offer.slot_states == {slot: "available"}
    no_slots = get_offer(conn, org.id, save_offer(conn, org.id, sample_offer()).id)
    assert no_slots is not None and no_slots.slot_states == {}


# --- Routes (#123)-----------------------------------------------------------------------


def test_list_is_scoped_to_the_organization(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    mine = save_offer(conn, org.id, sample_offer())
    other = create_org(conn, "Other Org")
    theirs = save_offer(conn, other.id, sample_offer())
    r = client.get("/api/offers", headers=org_headers)
    assert r.status_code == 200, r.text
    assert [row["id"] for row in r.json()] == [mine.id]
    patch = client.patch(f"/api/offers/{theirs.id}", headers=org_headers, json={"status": "sent"})
    assert patch.status_code == 404


def test_patch_saves_and_get_returns_it(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    body = {"edits": {"1": {"included": False}}}
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
    assert r.status_code == 200, r.text
    assert set(r.json()["edits"]) == {"1"}
    again = client.get(f"/api/offers/{saved.id}", headers=org_headers)
    assert again.json()["edits"] == r.json()["edits"]
    [row] = client.get("/api/offers", headers=org_headers).json()
    assert (row["total_eur"], row["included_count"]) == (0, 0)


def test_patch_rejects_a_blocked_creator(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    body = {"edits": {"3": {"included": True}}}
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
    assert r.status_code == 422
    assert client.get(f"/api/offers/{saved.id}", headers=org_headers).json()["edits"] == {}


def test_patch_rejects_huge_and_non_finite_prices(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, _editable_offer())
    for field in ("cpm_eur", "fee_eur"):
        for raw in ("1e30", "Infinity", "NaN", "0", "-1"):
            body = f'{{"edits": {{"1": {{"included": true, "{field}": {raw}}}}}}}'
            r = client.patch(
                f"/api/offers/{saved.id}",
                headers={**org_headers, "content-type": "application/json"},
                content=body,
            )
            assert r.status_code == 422, (field, raw, r.text)


def test_patch_rejects_unknown_fields(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"archive": True})
    assert r.status_code == 422
    body = {"edits": {"1": {"included": True, "cpm": 30}}}
    assert (
        client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body).status_code == 422
    )


def test_archiving_an_archived_offer_leaves_a_newer_live_run(
    conn: sqlite3.Connection, org: Organization
) -> None:
    older = save_offer(conn, org.id, sample_offer())
    update_offer(conn, org.id, older.id, OfferPatch(archived=True), NOW)
    newer = save_offer(conn, org.id, sample_offer())
    again = update_offer(conn, org.id, older.id, OfferPatch(archived=True), NOW)
    assert again is not None and [e.kind for e in again.events].count("archived") == 1
    live = get_offer(conn, org.id, newer.id)
    assert live is not None and live.archived_at is None
    assert [row.id for row in list_offers(conn, org.id)] == [newer.id]
    # restoring a live offer does not restore the archived sibling either
    update_offer(conn, org.id, newer.id, OfferPatch(archived=False), NOW)
    sibling = get_offer(conn, org.id, older.id)
    assert sibling is not None and sibling.archived_at is not None


def test_find_radar_offer_skips_archived_offers(
    conn: sqlite3.Connection, org: Organization
) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")  # the rival campaign row is not what is tested
    saved = save_offer(conn, org.id, sample_offer())
    conn.execute(
        "UPDATE offers SET source = 'radar', source_campaign_id = 5 WHERE id = ?", (saved.id,)
    )
    conn.commit()
    assert find_radar_offer(conn, org.id, 5, "Pepsi") == saved.id
    update_offer(conn, org.id, saved.id, OfferPatch(archived=True), NOW)
    assert find_radar_offer(conn, org.id, 5, "Pepsi") is None
    rebuilt = save_offer(conn, org.id, sample_offer())
    conn.execute(
        "UPDATE offers SET source = 'radar', source_campaign_id = 5 WHERE id = ?", (rebuilt.id,)
    )
    conn.commit()
    assert find_radar_offer(conn, org.id, 5, "Pepsi") == rebuilt.id


def test_archive_and_restore_never_touch_another_organization(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    mine = save_offer(conn, org.id, sample_offer())
    other = create_org(conn, "Other Org")
    theirs = save_offer(conn, other.id, sample_offer())
    r = client.patch(f"/api/offers/{mine.id}", headers=org_headers, json={"archived": True})
    assert r.status_code == 200, r.text
    survivor = get_offer(conn, other.id, theirs.id)
    assert survivor is not None and survivor.archived_at is None
    assert [e.kind for e in survivor.events] == ["built"]
    assert [row.id for row in list_offers(conn, other.id)] == [theirs.id]
    for archived in (True, False):
        r = client.patch(
            f"/api/offers/{theirs.id}", headers=org_headers, json={"archived": archived}
        )
        assert r.status_code == 404
    survivor = get_offer(conn, other.id, theirs.id)
    assert survivor is not None and survivor.archived_at is None


def test_earlier_runs_keep_their_own_status(conn: sqlite3.Connection, org: Organization) -> None:
    older = save_offer(conn, org.id, sample_offer())
    newer = save_offer(conn, org.id, sample_offer())
    update_offer(conn, org.id, older.id, OfferPatch(status="won"), NOW)
    [row] = list_offers(conn, org.id)
    assert row.id == newer.id and row.status == "draft"
    assert [(run.id, run.status) for run in row.earlier_runs] == [(older.id, "won")]


def test_restoring_a_brief_gives_every_restored_run_its_event(
    conn: sqlite3.Connection, org: Organization
) -> None:
    older = save_offer(conn, org.id, sample_offer())
    newer = save_offer(conn, org.id, sample_offer())
    update_offer(conn, org.id, newer.id, OfferPatch(archived=True), NOW)
    update_offer(conn, org.id, newer.id, OfferPatch(archived=False), NOW)
    for saved in (older, newer):
        offer = get_offer(conn, org.id, saved.id)
        assert offer is not None and offer.archived_at is None
        assert [e.kind for e in offer.events].count("restored") == 1


# --- Deliverables (#131, Part B) ----------------------------------------------------------

YOUTUBE_FORMATS = [
    FormatOption(format="youtube_integration", share=1.0),
    FormatOption(format="youtube_dedicated", share=2.0),
    FormatOption(format="youtube_short", share=0.25),
]

FLAT_BUILD = PriceBuild(
    mode="premium",
    base_eur=3500,
    category="soft_drinks",
    category_factor=1.0,
    factor_source="default",
    partner_factor=1.0,
)


def _packaged(creator: OfferCreator) -> OfferCreator:
    """The creator as a run builds it now: YouTube formats and the default package."""
    default = Deliverable(
        format="youtube_integration",
        quantity=1,
        share=1.0,
        unit_eur=creator.price_eur,
        total_eur=creator.price_eur,
    )
    return creator.model_copy(
        update={"main_platform": "youtube", "formats": YOUTUBE_FORMATS, "deliverables": [default]}
    )


def packaged_offer() -> Offer:
    """Alpha (CPM €35 over 100,000 views: €3,500) and Bravo (base fee €3,500, category and
    partner factors of 1), both included, each with the YouTube formats and the default
    package. Selly excluded."""
    base = sample_offer()
    creators = [
        _packaged(_creator(1, "Alpha", 3500.0, included=True)),
        _packaged(
            _creator(
                2, "Bravo", 3500.0, included=True, price_build=FLAT_BUILD, pricing_mode="premium"
            )
        ),
    ]
    tier1 = OfferTier(creators=creators, slots=[], internal_assets=[], total_eur=7000.0)
    return base.model_copy(update={"tier1": tier1})


def _patch(conn: sqlite3.Connection, org: Organization, edits: dict[int, object]) -> Offer:
    saved = save_offer(conn, org.id, packaged_offer())
    offer = update_offer(conn, org.id, saved.id, OfferPatch.model_validate({"edits": edits}), NOW)
    assert offer is not None
    return offer


def _current(
    conn: sqlite3.Connection, org: Organization, *, fee: float, short: int
) -> list[OfferCreator]:
    """Bravo after a saved fee and `short` YouTube Shorts on top of the integration."""
    offer = _patch(
        conn,
        org,
        {
            2: {
                "included": True,
                "fee_eur": fee,
                "deliverables": {"youtube_integration": 1, "youtube_short": short},
            }
        },
    )
    return [c for c in current_creators(offer) if c.creator_id == 2]


def test_extra_short_reprices_the_creator_and_the_total(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer = _patch(
        conn,
        org,
        {1: {"included": True, "deliverables": {"youtube_integration": 1, "youtube_short": 1}}},
    )
    assert offer.current_total == 4375.0 + 3500.0
    alpha = current_creators(offer)[0]
    assert alpha.price_eur == 4375.0
    assert alpha.deliverables == [
        Deliverable(
            format="youtube_integration", quantity=1, share=1.0, unit_eur=3500.0, total_eur=3500.0
        ),
        Deliverable(
            format="youtube_short", quantity=1, share=0.25, unit_eur=875.0, total_eur=875.0
        ),
    ]
    assert offer.events[-1].detail == (
        "Saved: Alpha: 1 × YouTube integration, 1 × YouTube Short · total €7,875.00"
    )
    row = conn.execute("SELECT total_eur FROM offers WHERE id = ?", (offer.id,)).fetchone()
    assert row["total_eur"] == offer.current_total


def test_edit_package_terms_chain(conn: sqlite3.Connection, org: Organization) -> None:
    """Review Focus 1: an edited fee with an extra deliverable and a deal term; the card's
    price, the saved total and the client link agree to the cent."""
    [bravo] = _current(conn, org, fee=4000.0, short=1)
    assert bravo.price_eur == 5000.0  # 4000 + 4000 × 0.25
    [row] = list_offers(conn, org.id)
    assert row.total_eur == 3500.0 + 5000.0
    offer = get_offer(conn, org.id, row.id)
    assert offer is not None and offer.current_total == row.total_eur
    shared = shared_offer(offer, "Test Org")
    assert [c.price_eur for c in shared.creators] == [3500.0, 5000.0]
    assert shared.tier1_total_eur == row.total_eur
    # Part E: 3 months of exclusivity on top of the fee and the package.
    terms = OfferPatch(terms=DealTerms(exclusivity="3_months"))
    termed = update_offer(conn, org.id, row.id, terms, NOW)
    assert termed is not None
    prices = [c.price_eur for c in current_creators(termed)]
    assert prices == [4550.0, 6500.0]  # 3500 × 1.3, (4000 + 1000) × 1.3
    [row] = list_offers(conn, org.id)
    stored = conn.execute("SELECT total_eur FROM offers WHERE id = ?", (row.id,)).fetchone()
    assert termed.current_total == row.total_eur == stored["total_eur"] == 11050.0
    shared = shared_offer(termed, "Test Org")
    assert [c.price_eur for c in shared.creators] == prices
    assert shared.tier1_total_eur == 11050.0


def _both_included(conn: sqlite3.Connection, org: Organization) -> Offer:
    """`sample_offer` saved with Bravo added by an edit: Alpha €2,500 and Bravo €2,000."""
    saved = save_offer(conn, org.id, sample_offer())
    offer = update_offer(
        conn, org.id, saved.id, OfferPatch(edits={2: CreatorEdit(included=True)}), NOW
    )
    assert offer is not None and offer.current_total == 4500.0
    return offer


def test_exclusivity_reprices_every_creator(conn: sqlite3.Connection, org: Organization) -> None:
    offer = _both_included(conn, org)
    patch = OfferPatch(terms=DealTerms(exclusivity="3_months"))
    termed = update_offer(conn, org.id, offer.id, patch, NOW)
    assert termed is not None
    assert termed.terms == DealTerms(exclusivity="3_months")
    assert [c.price_eur for c in current_creators(termed)] == [3250.0, 2600.0]
    assert termed.current_total == 5850.0
    assert termed.term_lines == [TermLine(label="Exclusivity, 3 months", factor=1.3)]
    row = conn.execute("SELECT total_eur FROM offers WHERE id = ?", (offer.id,)).fetchone()
    assert row["total_eur"] == 5850.0
    assert get_offer(conn, org.id, offer.id) == termed


def test_a_bench_creator_carries_the_terms() -> None:
    offer = sample_offer().model_copy(update={"terms": DealTerms(peak_season=True)})
    alpha, bravo = current_creators(offer)
    assert (alpha.included, alpha.price_eur) == (True, 3000.0)
    assert (bravo.included, bravo.price_eur) == (False, 2400.0)  # benched, still × 1.2
    assert current_total(offer) == 3000.0


def test_no_terms_prices_as_before() -> None:
    offer = packaged_offer()
    assert offer.terms == DealTerms()
    for creator in offer.tier1.creators:
        assert current_price(creator, None, []) == current_price(creator, None) == 3500.0
    assert [c.price_eur for c in current_creators(offer)] == [3500.0, 3500.0]
    assert current_total(offer) == 7000.0
    assert shared_offer(offer, "Test Org").term_lines == []


def test_old_offer_loads_with_no_terms(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    # A row saved before terms: the added column's default.
    conn.execute("UPDATE offers SET terms_json = '{}' WHERE id = ?", (saved.id,))
    conn.commit()
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.terms == DealTerms() and offer.term_lines == []
    assert offer.current_total == 2500.0
    assert offer.term_options is not None
    assert offer.term_options.exclusivity == {"3_months": 1.3, "6_months": 1.5}
    assert (offer.term_options.usage_rights, offer.term_options.peak_season) == (1.3, 1.2)


def test_each_changed_term_is_an_event(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())

    def set_terms(terms: DealTerms) -> list[str]:
        before = get_offer(conn, org.id, saved.id)
        assert before is not None
        after = update_offer(conn, org.id, saved.id, OfferPatch(terms=terms), NOW)
        assert after is not None
        return [e.detail for e in after.events[len(before.events) :] if e.kind == "terms"]

    assert set_terms(DealTerms(exclusivity="3_months", usage_rights=True)) == [
        "Exclusivity set to 3 months",
        "Usage rights set",
    ]
    assert set_terms(DealTerms(exclusivity="6_months", peak_season=True)) == [
        "Exclusivity set to 6 months",
        "Usage rights cleared",
        "Peak season set",
    ]
    assert set_terms(DealTerms(exclusivity="6_months", peak_season=True)) == []
    assert set_terms(DealTerms()) == ["Exclusivity cleared", "Peak season cleared"]
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.updated_at == NOW
    assert offer.current_total == 2500.0


def test_edits_and_terms_in_one_save(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    patch = OfferPatch(
        edits={2: CreatorEdit(included=True)}, terms=DealTerms(exclusivity="3_months")
    )
    offer = update_offer(conn, org.id, saved.id, patch, NOW)
    assert offer is not None and offer.current_total == 5850.0
    assert [e.kind for e in offer.events] == ["built", "edited", "terms"]
    assert offer.events[1].detail == "Saved: Bravo added · total €5,850.00"
    assert offer.events[2].detail == "Exclusivity set to 3 months"


def test_old_offer_keeps_its_total_and_shows_a_package(
    conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())  # creators with no formats or deliverables
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.current_total == 2500.0
    alpha = current_creators(offer)[0]
    assert alpha.price_eur == 2500.0
    assert alpha.deliverables == [
        Deliverable(format="package", quantity=1, share=1.0, unit_eur=2500.0, total_eur=2500.0)
    ]
    shared = shared_offer(offer, "Test Org")
    assert shared.creators[0].deliverables == [SharedDeliverable(format="package", quantity=1)]
    assert shared.tier1_total_eur == 2500.0


def test_unknown_format_and_empty_package_are_refused(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer = packaged_offer()
    with pytest.raises(EditError, match="^Alpha cannot deliver tiktok_video$"):
        normalize_edits(offer, {1: CreatorEdit(included=True, deliverables={"tiktok_video": 1})})
    with pytest.raises(EditError, match="^Alpha needs at least one deliverable$"):
        normalize_edits(
            offer,
            {1: CreatorEdit(included=True, deliverables={"youtube_integration": 0})},
        )
    # An offer saved before deliverables offers no formats: its package cannot change.
    with pytest.raises(EditError, match="^Alpha cannot deliver youtube_integration$"):
        normalize_edits(
            sample_offer(),
            {1: CreatorEdit(included=True, deliverables={"youtube_integration": 2})},
        )
    saved = save_offer(conn, org.id, offer)
    bad = OfferPatch(edits={1: CreatorEdit(included=True, deliverables={"youtube_short": 0})})
    with pytest.raises(EditError):
        update_offer(conn, org.id, saved.id, bad, NOW)
    after = get_offer(conn, org.id, saved.id)
    assert after is not None and after.edits == {} and after.current_total == 7000.0


def test_default_package_is_not_saved_as_an_edit() -> None:
    offer = packaged_offer()
    same: dict[DeliverableFormat, int] = {"youtube_integration": 1, "youtube_short": 0}
    assert normalize_edits(offer, {1: CreatorEdit(included=True, deliverables=same)}) == {}
    more: dict[DeliverableFormat, int] = {"youtube_short": 2, "youtube_integration": 1}
    assert normalize_edits(offer, {1: CreatorEdit(included=True, deliverables=more)}) == {
        1: CreatorEdit(included=True, deliverables={"youtube_integration": 1, "youtube_short": 2})
    }


def reach_offer() -> Offer:
    """Alpha (100,000 median views at €3,500) and Bravo (40,000 at €400), both included; Selly
    excluded."""
    base = sample_offer()
    alpha = _creator(1, "Alpha", 3500.0, included=True)
    bravo = _creator(2, "Bravo", 400.0, included=True).model_copy(
        update={"median_views_10": 40_000, "cpm_eur": 10.0}
    )
    tier1 = OfferTier(creators=[alpha, bravo], slots=[], internal_assets=[], total_eur=3900.0)
    return base.model_copy(update={"tier1": tier1})


def test_reach_by_hand_on_the_offer_and_the_list(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """F1: 100,000 + 40,000 views priced €3,500 + €400 give 140,000 views and €27.86."""
    saved = save_offer(conn, org.id, reach_offer())
    assert saved.reach == OfferReach(projected_views=140_000, cpm_eur=27.86, high_cpm_ratio=3.0)
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.reach == saved.reach
    assert reach_of(offer) == saved.reach
    [row] = list_offers(conn, org.id)
    assert (row.projected_views, row.cpm_eur) == (140_000, 27.86)
    shared = shared_offer(offer, "Test Org")
    assert (shared.projected_views, shared.cpm_eur) == (140_000, 27.86)


def test_reach_counts_the_posts_in_the_package(conn: sqlite3.Connection, org: Organization) -> None:
    """I2: 3 integrations at the same unit price cost 3x and project 3x the views, so the offer
    CPM does not move (€35.00): a package's price is not divided by one post's views."""
    saved = save_offer(conn, org.id, packaged_offer())
    assert saved.reach is not None and saved.reach.cpm_eur == 35.0
    patch = OfferPatch(
        edits={1: CreatorEdit(included=True, deliverables={"youtube_integration": 3})}
    )
    offer = update_offer(conn, org.id, saved.id, patch, NOW)
    assert offer is not None and offer.reach is not None
    assert offer.current_total == 14_000.0  # 3 x 3,500 + 3,500
    assert (offer.reach.projected_views, offer.reach.cpm_eur) == (400_000, 35.0)
    assert reach_of(offer) == offer.reach


def test_no_included_creator_gives_no_reach(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, reach_offer())
    patch = OfferPatch(edits={1: CreatorEdit(included=False), 2: CreatorEdit(included=False)})
    offer = update_offer(conn, org.id, saved.id, patch, NOW)
    assert offer is not None and offer.reach is not None
    assert (offer.reach.projected_views, offer.reach.cpm_eur) == (0, None)
    [row] = list_offers(conn, org.id)
    assert (row.projected_views, row.cpm_eur) == (0, None)
    shared = shared_offer(offer, "Test Org")
    assert (shared.projected_views, shared.cpm_eur) == (0, None)


def test_switching_a_creator_off_moves_the_reach(
    conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, reach_offer())
    offer = update_offer(
        conn, org.id, saved.id, OfferPatch(edits={2: CreatorEdit(included=False)}), NOW
    )
    assert offer is not None and offer.reach is not None
    assert (offer.reach.projected_views, offer.reach.cpm_eur) == (100_000, 35.0)
    # A term raises the price, not the views: the CPM follows the price.
    termed = update_offer(
        conn, org.id, saved.id, OfferPatch(terms=DealTerms(exclusivity="3_months")), NOW
    )
    assert termed is not None and termed.reach is not None
    assert (termed.reach.projected_views, termed.reach.cpm_eur) == (100_000, 45.5)


def test_tier2_changes_no_reach() -> None:
    """F5: a Tier 2 slot or owned event changes neither figure."""
    slot = mock("slot", Slot).model_copy(update={"value_eur": 15000.0, "previews": []})
    event = InternalAsset(
        id="event-1", kind="owned_event", name="Summer gig", description="", price_eur=5000.0
    )
    offer = reach_offer()
    with_tier2 = offer.model_copy(
        update={
            "tier2": OfferTier(
                creators=[], slots=[slot], internal_assets=[event], total_eur=23900.0
            )
        }
    )
    assert reach_of(with_tier2) == reach_of(offer)
    shared = shared_offer(with_tier2, "Test Org")
    assert (shared.projected_views, shared.cpm_eur) == (140_000, 27.86)


def test_a_patch_rejects_a_quantity_over_the_configured_maximum(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, packaged_offer())
    body = {"edits": {"1": {"included": True, "deliverables": {"youtube_short": 11}}}}
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json=body)
    assert r.status_code == 422, r.text


def test_max_quantity_comes_from_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_pricing()
    cfg.deliverables.max_quantity = 3
    monkeypatch.setattr("app.services.offers.load_pricing", lambda: cfg)
    offer = packaged_offer()
    ok: dict[DeliverableFormat, int] = {"youtube_integration": 1, "youtube_short": 3}
    assert normalize_edits(offer, {1: CreatorEdit(included=True, deliverables=ok)}) != {}
    with pytest.raises(EditError, match="^Alpha: at most 3 of youtube_short$"):
        normalize_edits(
            offer,
            {1: CreatorEdit(included=True, deliverables={"youtube_short": 4})},
        )


def test_a_format_option_carries_the_configured_maximum() -> None:
    assert FormatOption(format="youtube_short", share=0.25).max_quantity == 10


def _retuned(monkeypatch: pytest.MonkeyPatch, **terms: object) -> None:
    """Changes the deal-term factors in the config, as the team editing pricing.yaml would."""
    cfg = load_pricing()
    new = cfg.model_copy(update={"deal_terms": cfg.deal_terms.model_copy(update=terms)})
    monkeypatch.setattr("app.services.pricing.load_pricing", lambda: new)
    monkeypatch.setattr("app.services.offers.load_pricing", lambda: new)


def test_a_config_change_leaves_a_saved_deal_at_its_factors(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    offer = _both_included(conn, org)
    patch = OfferPatch(terms=DealTerms(exclusivity="6_months"))
    saved = update_offer(conn, org.id, offer.id, patch, NOW)
    assert saved is not None and saved.current_total == 6750.0  # 4500 × 1.5
    before_share = shared_offer(saved, "Test Org")

    _retuned(monkeypatch, exclusivity={"3_months": 1.3, "6_months": 2.0}, usage_rights=1.4)
    again = get_offer(conn, org.id, offer.id)
    assert again is not None
    assert again.current_total == saved.current_total == 6750.0
    assert [c.price_eur for c in current_creators(again)] == [3750.0, 3000.0]
    assert again.term_lines == [TermLine(label="Exclusivity, 6 months", factor=1.5)]
    assert shared_offer(again, "Test Org") == before_share
    assert again.term_options is not None
    assert again.term_options.exclusivity["6_months"] == 1.5  # the saved deal's
    assert again.term_options.exclusivity["3_months"] == 1.3
    assert again.term_options.usage_rights == 1.4  # not set: the config's

    # A term set later takes the config's factor now; the saved one keeps its own.
    both = update_offer(
        conn,
        org.id,
        offer.id,
        OfferPatch(terms=DealTerms(exclusivity="6_months", usage_rights=True)),
        NOW,
    )
    assert both is not None
    assert both.term_lines == [
        TermLine(label="Exclusivity, 6 months", factor=1.5),
        TermLine(label="Usage rights", factor=1.4),
    ]
    assert both.current_total == 9450.0  # 4500 × 1.5 × 1.4


def test_an_offer_saved_with_names_only_prices_at_the_config(
    conn: sqlite3.Connection, org: Organization
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    conn.execute(
        "UPDATE offers SET terms_json = ? WHERE id = ?",
        (
            json.dumps({"exclusivity": "3_months", "usage_rights": False, "peak_season": False}),
            saved.id,
        ),
    )
    conn.commit()
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.term_lines == [TermLine(label="Exclusivity, 3 months", factor=1.3)]
    assert offer.current_total == 3250.0


# --- Funnel roles (#131, Part G) -------------------------------------------------------------


def tiered_offer() -> Offer:
    """`packaged_offer` (Alpha and Bravo on YouTube) with Bravo on TikTok, a prop slot and an
    owned event in Tier 2."""
    base = packaged_offer()
    alpha, bravo = base.tier1.creators
    bravo = bravo.model_copy(update={"main_platform": "tiktok"})
    slot = mock("slot", Slot).model_copy(
        update={"value_eur": 15000.0, "previews": [], "integration_level": "prop"}
    )
    event = InternalAsset(
        id="event-1", kind="owned_event", name="Summer gig", description="", price_eur=5000.0
    )
    tier1 = base.tier1.model_copy(update={"creators": [alpha, bravo]})
    tier2 = OfferTier(creators=[], slots=[slot], internal_assets=[event], total_eur=27000.0)
    return base.model_copy(update={"tier1": tier1, "tier2": tier2})


def test_every_line_gets_its_role(conn: sqlite3.Connection, org: Organization) -> None:
    """G2: creators by their stored main platform, the slot by its level, the event by kind."""
    saved = save_offer(conn, org.id, tiered_offer())
    slot_id = saved.tier2.slots[0].id
    expected = LineRoles(
        creators={1: "consideration", 2: "awareness"},  # Selly: no platform, no role
        slots={slot_id: "consideration"},
        assets={"event-1": "awareness"},
    )
    assert saved.roles == expected
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.roles == expected
    assert line_roles(offer) == expected


def test_an_old_offer_gets_creator_roles_from_the_database(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """An offer saved before deliverables stores no main platform: the role comes from the
    creator's indexed posts."""
    from tests.test_platforms import _posts  # pyright: ignore[reportPrivateUsage]

    tuber = add_creator(conn, org.id, CreatorCreate(name="Tuber", youtube_handle="@t"))[0].id
    tok = add_creator(conn, org.id, CreatorCreate(name="Tok", tiktok_handle="@tok"))[0].id
    _posts(conn, tuber, "youtube", [1, 2])
    _posts(conn, tok, "tiktok", [1, 2])
    base = sample_offer()
    alpha, bravo = base.tier1.creators
    tier1 = base.tier1.model_copy(
        update={
            "creators": [
                alpha.model_copy(update={"creator_id": tuber}),
                bravo.model_copy(update={"creator_id": tok}),
            ]
        }
    )
    old = base.model_copy(update={"tier1": tier1})
    assert all(c.main_platform is None for c in old.tier1.creators)
    saved = save_offer(conn, org.id, old)
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.roles.creators == {tuber: "consideration", tok: "awareness"}
    assert line_roles(offer) == LineRoles()  # without the database there is nothing to read


def test_roles_change_no_price_or_total(conn: sqlite3.Connection, org: Organization) -> None:
    """G4: the role is shown only."""
    offer = tiered_offer()
    no_roles = offer.model_copy(update={"roles": LineRoles()})
    with_roles = offer.model_copy(update={"roles": line_roles(offer)})
    assert current_creators(no_roles) == current_creators(with_roles)
    assert current_total(no_roles) == current_total(with_roles)
    assert reach_of(no_roles) == reach_of(with_roles)


def test_a_creator_with_two_handles_and_no_posts_gets_no_role(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """The handle order would be a guess: no role, so no chip and no count."""
    from tests.test_platforms import _posts  # pyright: ignore[reportPrivateUsage]

    both = add_creator(
        conn, org.id, CreatorCreate(name="Both", youtube_handle="@b", tiktok_handle="@b")
    )[0].id
    tok = add_creator(conn, org.id, CreatorCreate(name="Tok", tiktok_handle="@tok"))[0].id
    _posts(conn, tok, "tiktok", [1, 2])
    base = sample_offer()
    alpha, bravo = base.tier1.creators
    tier1 = base.tier1.model_copy(
        update={
            "creators": [
                alpha.model_copy(update={"creator_id": both, "main_platform": None}),
                bravo.model_copy(update={"creator_id": tok, "main_platform": None}),
            ]
        }
    )
    saved = save_offer(conn, org.id, base.model_copy(update={"tier1": tier1}))
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    assert offer.roles.creators == {tok: "awareness"}


# --- Tracked links and promo codes (#131, Part C) --------------------------------------------

LANDING = "https://www.pepsi.ro/zero?src=ig#buy"


def _landing(
    client: TestClient, offer_id: int, headers: dict[str, str], url: str
) -> dict[str, Any]:
    r = client.patch(f"/api/offers/{offer_id}", headers=headers, json={"landing_url": url})
    assert r.status_code == 200, r.text
    return r.json()


def test_included_creators_get_a_code_before_the_landing_page(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """C1: the code needs no landing page; the link does. Only included creators are listed."""
    saved = save_offer(conn, org.id, sample_offer())
    assert saved.landing_url is None
    assert [(t.creator_id, t.name, t.link) for t in saved.tracking] == [(1, "Alpha", None)]
    assert saved.tracking[0].code == f"ALPHA{saved.id}"
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None and offer.tracking == saved.tracking and offer.proofs == []


def test_the_patch_saves_and_clears_the_landing_page(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    body = _landing(client, saved.id, org_headers, f"  {LANDING} ")
    assert body["landing_url"] == LANDING
    assert body["tracking"] == [
        {
            "creator_id": 1,
            "name": "Alpha",
            "code": f"ALPHA{saved.id}",
            "link": "https://www.pepsi.ro/zero?src=ig&utm_source=alpha&utm_medium=creator"
            f"&utm_campaign=pepsi-{saved.id}#buy",
        }
    ]
    again = client.get(f"/api/offers/{saved.id}", headers=org_headers).json()
    assert again["tracking"] == body["tracking"]
    # No event and no new "saved on": the landing page prices nothing.
    assert again["events"] == saved.model_dump(mode="json")["events"]
    assert again["updated_at"] is None
    cleared = _landing(client, saved.id, org_headers, "")
    assert cleared["landing_url"] is None
    assert [t["link"] for t in cleared["tracking"]] == [None]


def test_a_bad_landing_page_is_refused_and_nothing_saved(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:  # Review Focus 3
    saved = save_offer(conn, org.id, sample_offer())
    for bad in ("javascript:alert(1)", "pepsi.ro/zero", "ftp://pepsi.ro/x"):
        r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"landing_url": bad})
        assert r.status_code == 422, bad
        assert r.json()["detail"] == "The landing page must be an http or https link"
    too_long = "https://pepsi.ro/" + "a" * 500
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"landing_url": too_long})
    assert r.status_code == 422
    after = client.get(f"/api/offers/{saved.id}", headers=org_headers).json()
    assert after["landing_url"] is None


def test_a_won_deal_takes_the_landing_page(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    """The Won lock refuses edits and terms, never the landing page (Part A, plan C.1)."""
    saved = save_offer(conn, org.id, sample_offer())
    r = client.patch(f"/api/offers/{saved.id}", headers=org_headers, json={"status": "won"})
    assert r.status_code == 200, r.text
    body = _landing(client, saved.id, org_headers, LANDING)
    assert body["status"] == "won" and body["landing_url"] == LANDING
    assert body["tracking"][0]["link"] is not None


def test_codes_stay_put_when_a_creator_is_switched(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """Codes are made over every editable creator: switching one out changes no other code."""
    offer = sample_offer()
    alpha, bravo = offer.tier1.creators
    twins = offer.tier1.model_copy(
        update={
            "creators": [
                alpha,
                bravo.model_copy(update={"name": "alpha", "included": True}),
            ]
        }
    )
    saved = save_offer(conn, org.id, offer.model_copy(update={"tier1": twins}))
    codes = {t.creator_id: t.code for t in saved.tracking}
    assert codes == {1: f"ALPHA{saved.id}-1", 2: f"ALPHA{saved.id}-2"}
    off = update_offer(
        conn,
        org.id,
        saved.id,
        OfferPatch(edits={2: CreatorEdit(included=False)}),
        NOW,
    )
    assert off is not None
    assert [(t.creator_id, t.code) for t in off.tracking] == [(1, f"ALPHA{saved.id}-1")]


def test_twin_names_get_different_tracked_links(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """S1: two creators whose names share a slug never share a link; each link is stable."""
    offer = sample_offer()
    alpha, bravo = offer.tier1.creators
    twins = offer.tier1.model_copy(
        update={"creators": [alpha, bravo.model_copy(update={"name": "ALPHA", "included": True})]}
    )
    saved = save_offer(conn, org.id, offer.model_copy(update={"tier1": twins, "landing_url": None}))
    won = update_offer(
        conn, org.id, saved.id, OfferPatch(landing_url="https://www.pepsi.ro/zero"), NOW
    )
    assert won is not None
    links = {t.creator_id: t.link for t in won.tracking}
    assert links[1] != links[2]
    assert "utm_source=alpha-1&" in (links[1] or "") and "utm_source=alpha-2&" in (links[2] or "")
    off = update_offer(
        conn, org.id, saved.id, OfferPatch(edits={2: CreatorEdit(included=False)}), NOW
    )
    assert off is not None and [t.link for t in off.tracking] == [links[1]]
