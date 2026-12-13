"""The inbound run beyond #10: the brief check, pricing the brief's exclusions, assembling the
offer (#11, AC 2 and AC 3)."""

import asyncio
import sqlite3
import threading
import time
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.config import load_pricing
from app.graphs import events as events_module
from app.graphs import inbound
from app.graphs.events import Update, stream_events
from app.graphs.inbound import (
    STEPS,
    BrandPricing,
    Candidate,
    CreatorAudit,
    ExcludedCreator,
    InboundState,
    Tier1Pick,
    Tier2Pick,
    asking_brand,
    assemble_offer,
    audit_exposures,
    brand_pricing,
    build_inbound_graph,
    check_brief,
    price_creator,
    price_excluded,
    run_inbound,
    select_tier1,
    select_tier2,
)
from app.models.db import connect
from app.models.schemas import (
    Audience,
    BriefRunRequest,
    CompetitorExpansion,
    CreatorCreate,
    Finding,
    Offer,
    OfferTier,
    Organization,
    OwnAssetUpdate,
    ParsedBrief,
    PriceBuild,
    RunEvent,
    ScoreParts,
    SponsorCreate,
)
from app.services.audience import store_estimate
from app.services.creators import CreatorTerms
from app.services.llm import LlmConfigError, LlmError, ModelClient
from app.services.offers import get_offer
from app.services.orgs import add_creator, add_sponsor, create_org
from app.services.own_assets import update_asset
from app.services.pricing import (
    creator_price,
    effective_cpm,
    offer_price,
    offer_total,
    premium_price,
    tier2_cap,
)
from app.services.voice import load_snippets
from tests.test_concepts import ConceptClient
from tests.test_concepts import snippets as concept_snippets
from tests.test_concepts import store as store_snippets
from tests.test_contract import fixture_as_json
from tests.test_inbound import (
    Unreachable,
    add_exposure,
    add_post,
    make_premium,
    owned_event,
    vault_slot,
)
from tests.test_own_assets import add_asset
from tests.test_sponsors_api import BRAUN, ScriptedClient
from tests.test_vault import add_production, add_slot

TODAY = date(2026, 12, 12)
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
MEDIA = "http://testserver/"
EXPANSION = CompetitorExpansion(
    category="soft_drinks",
    competitors=["Coca-Cola"],
    adjacent_categories=[],
    cooldown_days=60,
    name_variants=["Pepsi Max"],
)


def parsed(**fields: object) -> ParsedBrief:
    base: dict[str, object] = {
        "brand": "Pepsi",
        "category": "soft_drinks",
        "budget_eur": 40000,
        "target_age_bands": ["13-17", "18-24"],
        "target_countries": ["RO"],
        "objectives": [],
        "mandatory_messages": [],
        "exclusions": ["alcohol"],
        "timeline": None,
    }
    return ParsedBrief.model_validate(base | fields)


def _pepsi(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Pepsi",
            category="soft_drinks",
            competitors=["Coca-Cola"],
            cooldown_days=60,
            name_variants=["Pepsi Max"],
        ),
    )


def _creator(conn: sqlite3.Connection, org_id: int, name: str) -> int:
    return add_creator(conn, org_id, CreatorCreate(name=name))[0].id


def _days_ago(days: int) -> datetime:
    return datetime(2026, 12, 12, 12, 0) - timedelta(days=days)


def priced_creator(
    conn: sqlite3.Connection, org_id: int, name: str, views: int, cpm: float | None
) -> int:
    cid = _creator(conn, org_id, name)
    conn.execute(
        "UPDATE creators SET median_views_10 = ?, default_cpm_eur = ?, comments_to_views = 0.01,"
        " avatar_url = ? WHERE id = ?",
        (views, cpm, f"https://img.example/{cid}.jpg", cid),
    )
    conn.commit()
    return cid


def _candidate(cid: int, name: str, views: int, cpm: float | None, score: float) -> Candidate:
    return Candidate(cid, name, views, cpm, score, ScoreParts(engagement_momentum=score))


# --- check_brief -------------------------------------------------------------------------


def test_check_brief_requires_brand_and_budget(conn: sqlite3.Connection, org: Organization) -> None:
    with pytest.raises(ValueError, match="^The brief needs a brand$"):
        check_brief(conn, org.id, parsed(brand=None))
    with pytest.raises(ValueError, match="^The brief needs a budget in euros$"):
        check_brief(conn, org.id, parsed(budget_eur=None))


def test_check_brief_takes_catalog_spelling(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    checked = check_brief(
        conn, org.id, parsed(brand="pepsi", category=None, target_countries=["ro"])
    )
    assert checked.brand == "Pepsi"
    assert checked.category == "soft_drinks"
    assert checked.target_countries == ["RO"]


def test_check_brief_keeps_unknown_brand(conn: sqlite3.Connection, org: Organization) -> None:
    checked = check_brief(conn, org.id, parsed(brand="Glovo", category="delivery"))
    assert (checked.brand, checked.category) == ("Glovo", "delivery")


# --- price_excluded ----------------------------------------------------------------------


def test_price_excluded_prices_and_carries_the_exposure(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = priced_creator(conn, org.id, "Drinker", 200_000, 12.5)
    exposure_id = add_exposure(conn, cid, "Ursus", "beer", "paid_ad", _days_ago(10))
    [priced] = price_excluded(
        conn, org.id, [ExcludedCreator(cid, "Drinker", "alcohol", exposure_id)], MEDIA
    )
    assert priced.exposure.id == exposure_id and priced.exposure.brand == "Ursus"
    assert (priced.median_views_10, priced.cpm_eur) == (200_000, 12.5)
    assert priced.price_eur == creator_price(200_000, 12.5) == 2500.0


def test_price_excluded_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    from app.services.orgs import create_org

    other = create_org(conn, "Other Org")
    cid = priced_creator(conn, other.id, "Elsewhere", 200_000, 12.5)
    exposure_id = add_exposure(conn, cid, "Ursus", "beer", "paid_ad", _days_ago(10))
    assert (
        price_excluded(
            conn, org.id, [ExcludedCreator(cid, "Elsewhere", "alcohol", exposure_id)], MEDIA
        )
        == []
    )


# --- assemble_offer ----------------------------------------------------------------------


def no_tier2(tier1: Tier1Pick, budget: float = 1000) -> Tier2Pick:
    """Tier 2 with nothing added: Tier 1's total, no slots or events."""
    return Tier2Pick(
        slots=[], internal_assets=[], total_eur=tier1.total_eur, cap_eur=tier2_cap(budget)
    )


def test_assemble_places_every_creator(conn: sqlite3.Connection, org: Organization) -> None:
    alpha = priced_creator(conn, org.id, "Alpha", 100_000, 10.0)  # €1,000
    bravo = priced_creator(conn, org.id, "Bravo", 300_000, 10.0)  # €3,000: over budget
    charlie = priced_creator(conn, org.id, "Charlie", 100_000, 5.0)  # €500
    selly = priced_creator(conn, org.id, "Selly", 100_000, 10.0)  # blocked
    drinker = priced_creator(conn, org.id, "Drinker", 200_000, 12.5)
    add_exposure(conn, selly, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    beer = add_exposure(conn, drinker, "Ursus", "beer", "paid_ad", _days_ago(10))

    brief = parsed(budget_eur=2000)
    asking = asking_brand(conn, org.id, brief, EXPANSION)
    audits = audit_exposures(
        conn, org.id, [alpha, bravo, charlie, selly, drinker], asking, TODAY, MEDIA
    )
    candidates = [
        _candidate(alpha, "Alpha", 100_000, 10.0, 0.9),
        _candidate(selly, "Selly", 100_000, 10.0, 0.8),
        _candidate(bravo, "Bravo", 300_000, 10.0, 0.7),
        _candidate(charlie, "Charlie", 100_000, 5.0, 0.6),
    ]
    tier1 = select_tier1(candidates, audits, 2000)
    exclusions = price_excluded(
        conn, org.id, [ExcludedCreator(drinker, "Drinker", "alcohol", beer)], MEDIA
    )

    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, tier1, audits, exclusions, TODAY, NOW,
        tier2=no_tier2(tier1),
    )  # fmt: skip

    assert [(c.name, c.included) for c in offer.tier1.creators] == [
        ("Alpha", True),
        ("Charlie", True),
        ("Bravo", False),
    ]
    assert offer.tier1.creators[0].avatar_url == f"https://img.example/{alpha}.jpg"
    assert [(c.name, c.severity, c.included) for c in offer.excluded] == [
        ("Selly", "hard_block", False),
        ("Drinker", "hard_block", False),
    ]
    assert offer.excluded[0].findings[0].exposure is not None
    hit = offer.excluded[1].findings[0]
    assert hit.severity == "hard_block"
    assert hit.reason == "The brief excludes 'alcohol': Ursus (beer) post 10 days ago"
    assert hit.exposure is not None and hit.exposure.id == beer
    assert offer.excluded[1].price_eur == 2500.0
    assert offer.tier2 == OfferTier(
        creators=offer.tier1.creators, slots=[], internal_assets=[], total_eur=1500.0
    )
    assert offer.tier1.total_eur == 1500.0
    assert (offer.id, offer.share_token, offer.source) == (0, "", "brief")
    assert (offer.brand, offer.category, offer.competitors) == (
        "Pepsi",
        "soft_drinks",
        ["Coca-Cola"],
    )
    assert offer.cooldown_days == 60 and offer.created_at == NOW
    assert offer.parsed_brief == brief


def test_totals_recompute_to_the_cent(conn: sqlite3.Connection, org: Organization) -> None:
    specs = [
        ("Dime", 1000, 0.10, 0.9),  # €0.10
        ("Twenty", 1000, 0.20, 0.8),  # €0.20
        ("Odd", 1000, 1234.565, 0.7),  # €1,234.565 → €1,234.57
        ("Late", 100_000, 10.0, 0.6),  # €1,000: over budget
    ]
    candidates: list[Candidate] = []
    for name, views, cpm, score in specs:
        cid = priced_creator(conn, org.id, name, views, cpm)
        candidates.append(_candidate(cid, name, views, cpm, score))
    audits = {c.creator_id: CreatorAudit(c.creator_id, "clean", []) for c in candidates}
    brief = parsed(budget_eur=1300)
    tier1 = select_tier1(candidates, audits, 1300)

    asking = asking_brand(conn, org.id, brief, EXPANSION)
    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, tier1, audits, [], TODAY, NOW,
        tier2=no_tier2(tier1),
    )  # fmt: skip

    for c in offer.tier1.creators:
        assert creator_price(c.median_views_10, c.cpm_eur) == c.price_eur
    included = [c.price_eur for c in offer.tier1.creators if c.included]
    assert included == [0.1, 0.2, 1234.57]
    assert offer.tier1.total_eur == offer_total(included) == 1234.87
    assert [c.name for c in offer.tier1.creators if not c.included] == ["Late"]


def test_offer_category_fallback(conn: sqlite3.Connection, org: Organization) -> None:
    brief = parsed(brand="Glovo", category=None)
    empty = select_tier1([], {}, 1000)
    offer = assemble_offer(
        conn,
        org.id,
        brief,
        None,
        asking_brand(conn, org.id, brief, None),
        empty,
        {},
        [],
        TODAY,
        NOW,
        tier2=no_tier2(empty),
    )
    assert offer.category == "uncategorized"
    assert offer.competitors == [] and offer.cooldown_days == 60
    assert offer.tier1.creators == [] and offer.tier1.total_eur == 0

    from_expansion = assemble_offer(
        conn, org.id, parsed(category=None), EXPANSION,
        asking_brand(conn, org.id, parsed(), EXPANSION, ["Wolt"]), empty, {}, [], TODAY, NOW,
        chips=["Wolt"], tier2=no_tier2(empty),
    )  # fmt: skip
    assert from_expansion.category == "soft_drinks"
    assert from_expansion.competitors == ["Wolt"]


def test_offer_lists_competitors_not_their_spellings(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Coca-Cola",
            category="soft_drinks",
            competitors=["Pepsi"],
            cooldown_days=90,
            name_variants=["Coke"],
        ),
    )
    brief = parsed()
    asking = asking_brand(conn, org.id, brief, EXPANSION)
    assert "Coke" in asking.competitors  # severity matches every spelling
    empty = select_tier1([], {}, 1000)
    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, empty, {}, [], TODAY, NOW, tier2=no_tier2(empty)
    )
    assert offer.competitors == ["Coca-Cola"]


def test_assemble_offer_fills_tier2(conn: sqlite3.Connection, org: Organization) -> None:
    alpha = priced_creator(conn, org.id, "Alpha", 100_000, 10.0)  # €1,000
    bravo = priced_creator(conn, org.id, "Bravo", 300_000, 10.0)  # €3,000: over budget
    brief = parsed(budget_eur=2000)
    asking = asking_brand(conn, org.id, brief, EXPANSION)
    audits = audit_exposures(conn, org.id, [alpha, bravo], asking, TODAY, MEDIA)
    candidates = [
        _candidate(alpha, "Alpha", 100_000, 10.0, 0.9),
        _candidate(bravo, "Bravo", 300_000, 10.0, 0.7),
    ]
    tier1 = select_tier1(candidates, audits, 2000)
    tier2 = select_tier2(
        tier1.total_eur, [vault_slot(7, 1500.25)], [owned_event("fest", 999.5)], 2000
    )

    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, tier1, audits, [], TODAY, NOW, tier2=tier2
    )

    assert offer.tier2.creators == offer.tier1.creators
    assert [s.id for s in offer.tier2.slots] == [7]
    assert [a.id for a in offer.tier2.internal_assets] == ["fest"]
    assert offer.tier2.total_eur == offer_total([offer.tier1.total_eur, 1500.25, 999.5]) == 3499.75
    assert offer.tier1.slots == [] and offer.tier1.internal_assets == []
    assert offer.tier1.total_eur == 1000.0


# --- The graph and its event stream (Task 4) ---------------------------------------------


def seed_run(conn: sqlite3.Connection, org: Organization) -> dict[str, int]:
    """Pepsi with Coca-Cola as competitor, a Selly-like creator with a Coca-Cola paid post 4
    days ago and two clean creators, all indexed with posts."""
    _pepsi(conn, org)
    ids = {
        "Selly": priced_creator(conn, org.id, "Selly", 100_000, 10.0),
        "Alpha": priced_creator(conn, org.id, "Alpha", 100_000, 10.0),
        "Bravo": priced_creator(conn, org.id, "Bravo", 50_000, 10.0),
    }
    for cid in ids.values():
        add_post(conn, cid, _days_ago(2))
        add_post(conn, cid, _days_ago(5))
    add_exposure(conn, ids["Selly"], "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    conn.commit()
    return ids


def run_request(**fields: object) -> BriefRunRequest:
    return BriefRunRequest(brief=parsed(**fields))


def collect(
    org_id: int, request: BriefRunRequest, llm: ModelClient | None = None
) -> list[RunEvent]:
    async def run() -> list[RunEvent]:
        client = llm or Unreachable()
        strong = Unreachable()  # no creator has a voice profile: no concept call
        return [e async for e in run_inbound(org_id, request, TODAY, MEDIA, client, strong=strong)]

    return asyncio.run(run())


def test_run_streams_every_step_and_ends_with_the_offer(
    conn: sqlite3.Connection, org: Organization
) -> None:  # AC 1
    seed_run(conn, org)
    events = collect(org.id, run_request(budget_eur=40000))

    for name in STEPS:
        mine = [(i, e) for i, e in enumerate(events) if e.step == name]
        assert [e.status for _, e in mine] == ["running", "done"], name
        assert all(e.detail for _, e in mine), name
    assert len(events) == 2 * len(STEPS)
    position = {(e.step, e.status): i for i, e in enumerate(events)}
    assert position["match_creators", "done"] < position["select_tiers", "running"]
    assert position["audit_exposures", "done"] < position["select_tiers", "running"]
    last = events[-1]
    assert (last.step, last.status) == ("save_offer", "done")
    assert all(e.result_id is None for e in events[:-1])
    row = conn.execute("SELECT id FROM offers WHERE org_id = ?", (org.id,)).fetchone()
    assert last.result_id == row["id"]


def test_failing_parallel_step_ends_the_stream(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:  # AC 6
    seed_run(conn, org)

    def boom(*args: object, **kwargs: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(inbound, "audit_exposures", boom)
    events = collect(org.id, run_request())
    assert events[-1] == RunEvent(step="audit_exposures", status="error", detail="boom")
    assert not any(e.step == "save_offer" for e in events)
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_brief_without_brand_fails_at_parse_brief(
    conn: sqlite3.Connection, org: Organization
) -> None:  # AC 6
    events = collect(org.id, run_request(brand=None))
    assert [(e.step, e.status, e.detail) for e in events] == [
        ("parse_brief", "running", events[0].detail),
        ("parse_brief", "error", "The brief needs a brand"),
    ]
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_stuck_step_times_out(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:  # AC 6
    seed_run(conn, org)
    real_match = inbound.match_creators

    def slow(*args: Any, **kwargs: Any) -> Any:
        time.sleep(1)
        return real_match(*args, **kwargs)

    monkeypatch.setattr(events_module, "RUN_TIMEOUT_S", 0.2)
    monkeypatch.setattr(inbound, "match_creators", slow)
    started = time.monotonic()
    events = collect(org.id, run_request())
    assert time.monotonic() - started < 2
    assert events[-1].status == "error"
    assert "longer than" in events[-1].detail
    assert not any(e.step == "save_offer" for e in events)


def test_timed_out_run_never_saves_the_offer_afterwards(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:  # AC 6, S1
    seed_run(conn, org)
    real_assemble = inbound.assemble_offer

    def slow(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.8)
        return real_assemble(*args, **kwargs)

    monkeypatch.setattr(events_module, "RUN_TIMEOUT_S", 0.2)
    monkeypatch.setattr(inbound, "assemble_offer", slow)
    events = collect(org.id, run_request())
    assert "longer than" in events[-1].detail
    time.sleep(1.5)  # the node thread outlives the stream; it must not write
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_save_node_skips_the_write_once_the_run_has_ended(
    conn: sqlite3.Connection, org: Organization
) -> None:  # S1
    import threading

    cancelled = threading.Event()
    cancelled.set()
    state: Any = {"cancelled": cancelled}
    with pytest.raises(RuntimeError, match="before the offer was saved"):
        inbound._save_node(state)  # pyright: ignore[reportPrivateUsage]
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_creator_indexed_after_the_snapshot_is_not_a_candidate(
    conn: sqlite3.Connection, org: Organization
) -> None:  # S2
    ids = seed_run(conn, org)
    snapshot = [ids["Alpha"], ids["Bravo"]]  # Selly was indexed after the snapshot
    match = inbound.match_creators(conn, org.id, [], TODAY, snapshot)
    assert {c.creator_id for c in match.candidates} == set(snapshot)
    assert "Selly" in match.not_indexed


# --- A brief brand outside the catalog (#51, AC 4) --------------------------------------

SUGGESTED = " · suggested by the model: not in the catalog"


def test_run_unknown_brand_gets_competitors(conn: sqlite3.Connection, org: Organization) -> None:
    selly = priced_creator(conn, org.id, "Selly", 100_000, 10.0)
    add_post(conn, selly, _days_ago(2))
    add_exposure(conn, selly, "Philips", "beauty", "paid_ad", _days_ago(5))
    conn.commit()
    request = run_request(brand="Braun", category="beauty", exclusions=[])
    events = collect(org.id, request, ScriptedClient(BRAUN))
    [expand] = [e for e in events if e.step == "expand_competitors" and e.status == "done"]
    assert expand.detail.endswith(SUGGESTED)
    last = events[-1]
    assert (last.step, last.status) == ("save_offer", "done") and last.result_id is not None
    offer = get_offer(conn, org.id, last.result_id)
    assert offer is not None
    assert offer.competitors == ["Philips", "Remington"]
    [excluded] = offer.excluded
    assert (excluded.name, excluded.severity) == ("Selly", "hard_block")


def test_run_known_brand_has_no_suggestion_note(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    events = collect(org.id, run_request())
    [expand] = [e for e in events if e.step == "expand_competitors" and e.status == "done"]
    assert not expand.detail.endswith(SUGGESTED)


def test_run_llm_failure_at_expand_ends_the_stream(
    conn: sqlite3.Connection, org: Organization
) -> None:
    failing = ScriptedClient(LlmError("Gemini rate limit: try again in a minute"))
    events = collect(org.id, run_request(brand="Braun"), failing)
    assert events[-1] == RunEvent(
        step="expand_competitors",
        status="error",
        detail="Gemini rate limit: try again in a minute",
    )
    assert conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_run_with_chips_skips_the_suggestion(conn: sqlite3.Connection, org: Organization) -> None:
    request = run_request(brand="Braun", category="beauty", exclusions=[]).model_copy(
        update={"competitors": ["Philips"]}
    )
    failing = ScriptedClient(LlmError("Gemini rate limit: try again in a minute"))
    events = collect(org.id, request, failing)
    [expand] = [e for e in events if e.step == "expand_competitors" and e.status == "done"]
    assert expand.detail.startswith("1 competitors from your chips: Philips")
    assert not expand.detail.endswith(SUGGESTED)
    assert events[-1].step == "save_offer" and events[-1].status == "done"


# --- The under-18 limit in the offer (#17) -----------------------------------------------


def test_offer_lists_audience_exclusion(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    teen = Audience(
        source="estimated",
        age_band_shares={"13-17": 0.34, "18-24": 0.66},
        country_shares={"RO": 1.0},
        language_mix={"ro": 1.0},
        confidence=0.9,
    )
    store_estimate(conn, ids["Alpha"], teen)
    events = collect(org.id, run_request(budget_eur=40000, max_under18_share=0.10))
    match_done = next(e for e in events if (e.step, e.status) == ("match_creators", "done"))
    assert "1 over the under-18 limit" in (match_done.detail or "")
    offer = get_offer(conn, org.id, events[-1].result_id or 0)
    assert offer is not None
    assert ids["Alpha"] not in [c.creator_id for c in offer.tier1.creators]
    [alpha] = [c for c in offer.excluded if c.creator_id == ids["Alpha"]]
    assert (alpha.severity, alpha.included, alpha.match_score) == ("hard_block", False, 0.0)
    assert alpha.findings[0].reason == (
        "Under-18 audience 34% (estimated, confidence 0.90) is above the brief's 10% limit"
    )
    assert alpha.findings[0].exposure is None
    assert alpha.audience is not None and alpha.audience.source == "estimated"
    assert alpha.price_eur == creator_price(100_000, 10.0)


# --- Tier 2 in the run (#18) -------------------------------------------------------------


def add_event(conn: sqlite3.Connection, org_id: int, partners: list[str] | None = None) -> None:
    """One owned event (€25,000) of `org_id` in `own_assets`, as the run reads it (#138)."""
    add_asset(conn, org_id, "Fest", 25000, partners, key="owned-event-fest")


def saved_offer(conn: sqlite3.Connection, org: Organization, events: list[RunEvent]) -> Offer:
    offer_id = events[-1].result_id
    assert offer_id is not None, events[-1]
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    return offer


def test_run_has_query_vault_step(conn: sqlite3.Connection, org: Organization) -> None:
    assert STEPS == (
        "parse_brief",
        "expand_competitors",
        "match_creators",
        "audit_exposures",
        "query_vault",
        "select_tiers",
        "generate_concepts",
        "compute_pricing",
        "assemble_offer",
        "save_offer",
    )
    seed_run(conn, org)
    events = collect(org.id, run_request())
    position = {(e.step, e.status): i for i, e in enumerate(events)}
    assert position["expand_competitors", "done"] < position["query_vault", "running"]
    assert position["query_vault", "done"] < position["select_tiers", "running"]
    assert events[-1].step == "save_offer"


def test_run_tier2_owned_events_only_until_vault_fills(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    add_event(conn, org.id)
    events = collect(org.id, run_request())
    offer = saved_offer(conn, org, events)
    assert offer.tier2.slots == []
    assert [a.name for a in offer.tier2.internal_assets] == ["Fest"]
    assert offer.tier2.total_eur == offer_total([offer.tier1.total_eur, 25000.0])
    vault = next(e for e in events if e.step == "query_vault" and e.status == "done")
    assert vault.detail == "0 Vault slots · 1 owned events"
    pricing = next(e for e in events if e.step == "compute_pricing" and e.status == "done")
    assert pricing.detail == "Tier 1 €1,500.00 of €40,000.00 · Tier 2 €26,500.00 of €88,000.00"


def test_run_tier2_includes_published_slot(conn: sqlite3.Connection, org: Organization) -> None:
    seed_run(conn, org)
    add_event(conn, create_org(conn, "Another Org").id)
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks", value=7000)
    conn.commit()
    events = collect(org.id, run_request())
    offer = saved_offer(conn, org, events)
    assert [s.id for s in offer.tier2.slots] == [slot]
    assert offer.tier2.total_eur == offer_total([offer.tier1.total_eur, 7000.0])
    select = next(e for e in events if e.step == "select_tiers" and e.status == "done")
    assert select.detail is not None and select.detail.endswith(" · Tier 2: 1 slots, 0 events")


def test_run_tier2_without_events_equals_tier1(conn: sqlite3.Connection, org: Organization) -> None:
    seed_run(conn, org)
    add_event(conn, create_org(conn, "Another Org").id)
    offer = saved_offer(conn, org, collect(org.id, run_request()))
    assert offer.tier2.creators == offer.tier1.creators
    assert offer.tier2.slots == [] and offer.tier2.internal_assets == []
    assert offer.tier2.total_eur == offer.tier1.total_eur


def test_run_pepsi_gets_no_coke_festival(conn: sqlite3.Connection, org: Organization) -> None:
    seed_run(conn, org)
    add_event(conn, org.id, ["Coca-Cola"])
    events = collect(org.id, run_request())
    offer = saved_offer(conn, org, events)
    assert offer.tier2.internal_assets == []
    vault = next(e for e in events if e.step == "query_vault" and e.status == "done")
    assert vault.detail == (
        "0 Vault slots · 0 owned events · 1 left out: a competitor is a partner"
    )


def add_track(
    conn: sqlite3.Connection, org_id: int, name: str, price: float, categories: list[str]
) -> None:
    """A catalog track of `org_id`, read for `categories` (#141)."""
    track = add_asset(conn, org_id, name, price, kind="music_sync")
    update_asset(conn, org_id, track.id, OwnAssetUpdate(categories=categories))


def test_run_tier2_offers_the_track_suited_to_the_category(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    add_track(conn, org.id, "Summer song", 8000, ["soft_drinks", "snacks"])
    add_track(conn, org.id, "Bar song", 9000, ["beer"])
    events = collect(org.id, run_request())
    offer = saved_offer(conn, org, events)
    assert [(a.name, a.kind) for a in offer.tier2.internal_assets] == [
        ("Summer song", "music_sync")
    ]
    assert offer.tier2.total_eur == offer_total([offer.tier1.total_eur, 8000.0])
    vault = next(e for e in events if e.step == "query_vault" and e.status == "done")
    assert vault.detail == "0 Vault slots · 0 owned events · 1 tracks"
    select = next(e for e in events if e.step == "select_tiers" and e.status == "done")
    assert select.detail is not None and select.detail.endswith(
        " · Tier 2: 0 slots, 0 events, 1 tracks"
    )


def test_run_tier2_skips_a_track_the_brief_excludes(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    add_track(conn, org.id, "Party song", 9000, ["soft_drinks", "beer"])
    add_track(conn, org.id, "Summer song", 8000, ["soft_drinks"])
    events = collect(org.id, run_request(exclusions=["alcohol"]))
    offer = saved_offer(conn, org, events)
    assert [a.name for a in offer.tier2.internal_assets] == ["Summer song"]


def test_run_tier2_searches_the_category_the_offer_shows(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """A brand outside the catalog has no brief category: the expansion's category is the
    one the offer is labelled with, and the one Tier 2 must search."""
    slot = add_slot(conn, add_production(conn, org.id, "Film A"), "soft_drinks", value=7000)
    conn.commit()
    answer = {**BRAUN, "category": "soft_drinks", "adjacent_categories": []}
    events = collect(
        org.id,
        run_request(brand="Fanta", category=None, exclusions=[]),
        ScriptedClient(answer),
    )
    offer = saved_offer(conn, org, events)
    assert offer.category == "soft_drinks"
    assert [s.id for s in offer.tier2.slots] == [slot]


def _match_detail_of(events: list[RunEvent]) -> str:
    done = [e for e in events if (e.step, e.status) == ("match_creators", "done")]
    assert done and done[0].detail
    return done[0].detail


def test_run_scores_tone_fit_from_profiles(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    for name in ("Alpha", "Bravo"):
        conn.execute(
            "UPDATE creators SET tone_summary = ? WHERE id = ?", (f"{name} voice", ids[name])
        )
    conn.commit()
    client = ScriptedClient(
        {
            "fits": [
                {"creator_id": ids["Alpha"], "tone_fit": 0.2},
                {"creator_id": ids["Bravo"], "tone_fit": 0.9},
            ]
        }
    )
    events = collect(org.id, run_request(), client)
    assert "tone fit unavailable" not in _match_detail_of(events)
    parts = {c.creator_id: c.score_parts for c in saved_offer(conn, org, events).tier1.creators}
    assert parts[ids["Alpha"]].tone_fit == 0.2
    assert parts[ids["Bravo"]].tone_fit == 0.9
    assert len(client.users) == 1


def test_run_without_tone_model_still_scores(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    conn.execute("UPDATE creators SET tone_summary = 'calm' WHERE id = ?", (ids["Alpha"],))
    conn.commit()
    events = collect(org.id, run_request(), ScriptedClient(LlmError("Gemini returned 500")))
    assert _match_detail_of(events).endswith("· tone fit unavailable")
    offer = saved_offer(conn, org, events)
    assert all(c.score_parts.tone_fit is None for c in offer.tier1.creators)


# --- generate_concepts (#56) -----------------------------------------------------------------


def seed_profiles(conn: sqlite3.Connection, *creator_ids: int) -> None:
    for cid in creator_ids:
        store_snippets(conn, concept_snippets(cid))


def collect_with(
    org_id: int, request: BriefRunRequest, strong: ModelClient, llm: ModelClient | None = None
) -> list[RunEvent]:
    async def run() -> list[RunEvent]:
        fast = llm or Unreachable()
        return [e async for e in run_inbound(org_id, request, TODAY, MEDIA, fast, strong=strong)]

    return asyncio.run(run())


# --- Counter-campaign hooks (#34) ---------------------------------------------------------


def test_assemble_offer_carries_source(conn: sqlite3.Connection, org: Organization) -> None:
    brief = parsed()
    asking = asking_brand(conn, org.id, brief, EXPANSION)
    tier1 = select_tier1([], {}, 1000)
    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, tier1, {}, [], TODAY, NOW,
        tier2=no_tier2(tier1), source="radar", source_campaign_id=7,
    )  # fmt: skip
    assert (offer.source, offer.source_campaign_id) == ("radar", 7)


FORCED = "Ran Coca-Cola's paid campaign: blocked for this counter-campaign"


def forced_first_step(blocked: dict[int, Finding]) -> inbound.FirstStep:
    """A first step like the counter-campaign's: the request's brief, checked, plus blocks."""

    def node(state: InboundState) -> Update:
        with closing(connect()) as conn:
            brief = check_brief(conn, state["org_id"], state["request"].brief)
        return {"brief": brief, "blocked": blocked, "source": "radar", "source_campaign_id": None}

    return ("build_synthetic_brief", node, lambda state, update: "synthetic")


def collect_graph(
    org_id: int, request: BriefRunRequest, first: inbound.FirstStep
) -> list[RunEvent]:
    async def run() -> list[RunEvent]:
        cancelled = threading.Event()
        state: dict[str, Any] = {
            "cancelled": cancelled,
            "org_id": org_id,
            "request": request,
            "today": TODAY,
            "media_base": MEDIA,
            "llm": Unreachable(),
            "strong": Unreachable(),
            "source": "brief",
            "source_campaign_id": None,
            "blocked": {},
        }
        graph = build_inbound_graph(first)
        return [e async for e in stream_events(graph, state, cancelled)]

    return asyncio.run(run())


def _detail_of(events: list[RunEvent], name: str) -> str:
    done = [e for e in events if (e.step, e.status) == (name, "done")]
    assert done and done[0].detail, name
    return done[0].detail


def test_offer_has_three_concepts_per_tier1_creator(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    seed_profiles(conn, ids["Alpha"], ids["Bravo"])
    strong = ConceptClient()

    events = collect_with(org.id, run_request(), strong)

    offer = saved_offer(conn, org, events)
    included = [c for c in offer.tier1.creators if c.included]
    assert {c.creator_id for c in included} == {ids["Alpha"], ids["Bravo"]}
    for c in included:
        stored = {s.id for s in load_snippets(conn, org.id, c.creator_id)}
        assert len(c.concepts) == 3
        assert all(k.quoted_snippet_id in stored for k in c.concepts)
    assert all(c.concepts == [] for c in offer.tier1.creators if not c.included)
    assert len(strong.calls) == 2
    assert _detail_of(events, "generate_concepts") == "6 concepts for 2 Tier 1 creators"


def test_generate_concepts_step_streams(conn: sqlite3.Connection, org: Organization) -> None:
    seed_run(conn, org)
    events = collect_with(org.id, run_request(), ConceptClient())
    steps = list(dict.fromkeys(e.step for e in events))
    assert set(steps) == set(STEPS)
    mine = [e.status for e in events if e.step == "generate_concepts"]
    assert mine == ["running", "done"]
    position = {(e.step, e.status): i for i, e in enumerate(events)}
    assert position["select_tiers", "done"] < position["generate_concepts", "running"]
    assert position["generate_concepts", "done"] < position["assemble_offer", "running"]


def test_run_saves_offer_when_strong_llm_fails(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    seed_profiles(conn, ids["Alpha"], ids["Bravo"])

    def no_key(_: str) -> None:
        raise LlmConfigError("ANTHROPIC_API_KEY is not set")

    events = collect_with(org.id, run_request(), ConceptClient(before=no_key))

    offer = saved_offer(conn, org, events)
    assert all(c.concepts == [] for c in offer.tier1.creators)
    detail = _detail_of(events, "generate_concepts")
    assert "concepts unavailable: ANTHROPIC_API_KEY is not set (Alpha, Bravo)" in detail


def test_creator_without_profile_gets_no_concepts(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    seed_profiles(conn, ids["Alpha"])
    strong = ConceptClient()

    events = collect_with(org.id, run_request(), strong)

    by_id = {c.creator_id: c for c in saved_offer(conn, org, events).tier1.creators}
    assert len(by_id[ids["Alpha"]].concepts) == 3
    assert by_id[ids["Bravo"]].concepts == []
    assert len(strong.calls) == 1
    assert _detail_of(events, "generate_concepts") == (
        "3 concepts for 2 Tier 1 creators · 1 without a voice profile"
    )


def test_custom_first_step_replaces_parse_brief() -> None:
    graph = build_inbound_graph(forced_first_step({}))
    nodes = set(graph.get_graph().nodes)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    assert "build_synthetic_brief" in nodes and "parse_brief" not in nodes
    assert set(STEPS[1:]) <= nodes


def test_forced_block_run_saves_a_radar_offer(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    blocked = {ids["Alpha"]: Finding(severity="hard_block", reason=FORCED)}
    events = collect_graph(org.id, run_request(budget_eur=40000), forced_first_step(blocked))
    assert events[0].step == "build_synthetic_brief"
    assert {e.step for e in events} == {"build_synthetic_brief", *STEPS[1:]}
    assert events[-1].status == "done", events[-1]
    offer = saved_offer(conn, org, events)
    assert offer.source == "radar"
    assert ids["Alpha"] not in [c.creator_id for c in offer.tier1.creators]
    [alpha] = [c for c in offer.excluded if c.creator_id == ids["Alpha"]]
    assert alpha.severity == "hard_block" and alpha.findings[0].reason == FORCED


def test_audience_excluded_rival_listed_once(conn: sqlite3.Connection, org: Organization) -> None:
    ids = seed_run(conn, org)
    teen = Audience(
        source="estimated",
        age_band_shares={"13-17": 0.34, "18-24": 0.66},
        country_shares={"RO": 1.0},
        language_mix={"ro": 1.0},
        confidence=0.9,
    )
    store_estimate(conn, ids["Alpha"], teen)
    blocked = {ids["Alpha"]: Finding(severity="hard_block", reason=FORCED)}
    request = run_request(budget_eur=40000, max_under18_share=0.10)
    offer = saved_offer(conn, org, collect_graph(org.id, request, forced_first_step(blocked)))
    alphas = [c for c in offer.excluded if c.creator_id == ids["Alpha"]]
    assert len(alphas) == 1
    assert alphas[0].severity == "hard_block"
    assert FORCED in [f.reason for f in alphas[0].findings]


# --- premium price (#89) -----------------------------------------------------------------


def _sponsor(conn: sqlite3.Connection, org: Organization, brand: str, category: str,
             partner: bool = False, variants: Sequence[str] = ()) -> None:  # fmt: skip
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand=brand,
            category=category,
            is_ecosystem_partner=partner,
            name_variants=list(variants),
        ),
    )


def test_select_tier1_prices_premium_with_the_brand() -> None:
    premium = Candidate(
        creator_id=1, name="Alpha", median_views_10=100_000, default_cpm_eur=None,
        match_score=0.9, score_parts=ScoreParts(), terms=CreatorTerms(15000, (), {}),
    )  # fmt: skip
    plain = Candidate(
        creator_id=2, name="Bravo", median_views_10=50_000, default_cpm_eur=10.0,
        match_score=0.8, score_parts=ScoreParts(),
    )  # fmt: skip
    audits = {c.creator_id: CreatorAudit(c.creator_id, "clean", []) for c in (premium, plain)}
    pick = select_tier1([premium, plain], audits, 100_000, brand=BrandPricing("betting", False))

    alpha, bravo = pick.picked
    assert alpha.price_eur == 27000.0
    assert alpha.build == PriceBuild(
        mode="premium", base_eur=15000, category="betting", category_factor=1.8,
        factor_source="org", partner_factor=1.0,
    )  # fmt: skip
    assert alpha.cpm_eur == effective_cpm(27000.0, 100_000)
    # a CPM creator takes the category multiplier too
    assert bravo.price_eur == 900.0 == creator_price(50_000, 10.0) * 1.8
    assert bravo.build is not None
    assert (bravo.build.mode, bravo.build.base_eur, bravo.build.base_cpm_eur) == (
        "cpm",
        500.0,
        10.0,
    )


def test_premium_price_without_category_is_the_base_fee() -> None:  # Review Focus 2
    price = price_creator(100_000, None, CreatorTerms(15000, (), {}), BrandPricing(None, False),
                          load_pricing())  # fmt: skip
    assert price.price_eur == 15000.0
    assert (price.build.category_factor, price.build.factor_source) == (1.0, "default")


def test_brand_pricing_partner_by_any_spelling(
    conn: sqlite3.Connection, org: Organization
) -> None:  # Review Focus 3
    _sponsor(conn, org, "Coca-Cola", "soft_drinks", partner=True, variants=["Coca Cola"])
    assert brand_pricing(conn, org.id, "coca cola", "soft_drinks").is_partner is True
    assert brand_pricing(conn, org.id, "Unknown Brand", "soft_drinks").is_partner is False
    assert brand_pricing(conn, org.id, None, None).is_partner is False


def test_price_excluded_prices_a_premium_creator(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    make_premium(conn, ids["Selly"], 20000)
    exposure_id = conn.execute(
        "SELECT id FROM brand_exposures WHERE creator_id = ?", (ids["Selly"],)
    ).fetchone()["id"]
    excluded = [ExcludedCreator(ids["Selly"], "Selly", "soft drinks", exposure_id)]
    brand = BrandPricing("energy_drinks", False)
    (priced,) = price_excluded(conn, org.id, excluded, MEDIA, brand=brand)
    assert priced.price_eur == premium_price(20000, "energy_drinks", False) == 23000.0
    assert priced.build is not None and priced.build.mode == "premium"


def _prices(offer: Offer) -> dict[str, float]:
    return {c.name: c.price_eur for c in (*offer.tier1.creators, *offer.excluded)}


def test_two_briefs_same_roster(conn: sqlite3.Connection, org: Organization) -> None:  # AC 2, 5
    ids = seed_run(conn, org)
    make_premium(conn, ids["Alpha"], 15000)
    _sponsor(conn, org, "Betano", "betting")
    _sponsor(conn, org, "Coca-Cola", "soft_drinks", partner=True)

    offers: list[Offer] = []
    for brand, category in (("Betano", "betting"), ("Coca-Cola", "soft_drinks")):
        events = collect(
            org.id, run_request(brand=brand, category=category, budget_eur=100000, exclusions=[])
        )
        offer = get_offer(conn, org.id, events[-1].result_id or 0)
        assert offer is not None
        offers.append(offer)
        included = [c.price_eur for c in offer.tier1.creators if c.included]
        assert offer.tier1.total_eur == offer_total(included)

    betano, coca = offers
    a, b = _prices(betano), _prices(coca)
    assert set(a) == set(b)
    assert (a["Alpha"], b["Alpha"]) == (27000.0, 13500.0)
    alpha = next(c for c in coca.tier1.creators if c.name == "Alpha")
    assert alpha.pricing_mode == "premium"
    assert alpha.price_build is not None and alpha.price_build.partner_factor == 0.9
    # every creator, CPM ones included, moves with the brand: betting × 1.8, partner × 0.9
    for offer, factor, partner in ((betano, 1.8, 1.0), (coca, 1.0, 0.9)):
        for c in (*offer.tier1.creators, *offer.excluded):
            assert c.price_build is not None, c.name
            build = c.price_build
            assert (build.category_factor, build.partner_factor) == (factor, partner), c.name
            if c.name != "Alpha":
                assert build.mode == c.pricing_mode == "cpm"
                assert build.base_cpm_eur is not None
                exact = c.median_views_10 / 1000 * build.base_cpm_eur
                assert c.price_eur == offer_price(exact, factor, partner), c.name


def test_run_refused_premium_is_excluded_with_the_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    make_premium(conn, ids["Alpha"], 15000, ["betting"])
    _sponsor(conn, org, "Betano", "betting")
    events = collect(
        org.id,
        run_request(brand="Betano", category="betting", budget_eur=100000, exclusions=[]),
    )
    offer = get_offer(conn, org.id, events[-1].result_id or 0)
    assert offer is not None

    (alpha,) = [c for c in offer.excluded if c.creator_id == ids["Alpha"]]
    assert alpha.severity == "hard_block"
    assert alpha.findings[0].reason == "Alpha does not work with betting brands"
    assert alpha.price_eur == 27000.0
    assert alpha.pricing_mode == "premium"
    for tier in (offer.tier1, offer.tier2):
        assert ids["Alpha"] not in [c.creator_id for c in tier.creators]
    included = [c.price_eur for c in offer.tier1.creators if c.included]
    assert offer.tier1.total_eur == offer_total(included)


def test_price_creator_cpm_with_org_default() -> None:
    terms = CreatorTerms(None, (), {})
    p = price_creator(200000, 10.0, terms, BrandPricing("betting", False), load_pricing())
    assert (p.price_eur, p.cpm_eur) == (3600.00, 18.00)
    b = p.build
    assert (b.mode, b.base_eur, b.base_cpm_eur, b.category_factor, b.factor_source) == (
        "cpm",
        2000.00,
        10.0,
        1.8,
        "org",
    )


def test_price_creator_own_rule_and_partner() -> None:  # 25,000 × 5 × 0.9
    terms = CreatorTerms(25000.0, (), {"betting": 5.0})
    p = price_creator(55750, None, terms, BrandPricing("betting", True), load_pricing())
    assert p.price_eur == 112500.00
    assert p.build.factor_source == "creator" and p.build.partner_factor == 0.9
    assert (p.build.mode, p.build.base_eur, p.build.base_cpm_eur) == ("premium", 25000.0, None)


def test_price_creator_cpm_at_one_is_unchanged() -> None:  # soft_drinks, no partner
    terms = CreatorTerms(None, (), {})
    p = price_creator(55750, None, terms, BrandPricing("soft_drinks", False), load_pricing())
    assert (p.price_eur, p.cpm_eur) == (creator_price(55750, 10.0), 10.0)
    assert p.build.factor_source == "default"


def test_price_creator_without_category_ignores_own_rules() -> None:
    terms = CreatorTerms(None, (), {"betting": 5.0})
    p = price_creator(200000, 10.0, terms, BrandPricing(None, False), load_pricing())
    assert (p.price_eur, p.build.category_factor, p.build.factor_source) == (2000.0, 1.0, "default")


def test_run_refused_creator_reason_has_no_premium_wording(
    conn: sqlite3.Connection, org: Organization
) -> None:  # a CPM creator refuses too
    ids = seed_run(conn, org)
    conn.execute(
        "UPDATE creators SET refused_categories_json = '[\"betting\"]' WHERE id = ?",
        (ids["Bravo"],),
    )
    conn.commit()
    _sponsor(conn, org, "Betano", "betting")
    events = collect(
        org.id,
        run_request(brand="Betano", category="betting", budget_eur=100000, exclusions=[]),
    )
    offer = get_offer(conn, org.id, events[-1].result_id or 0)
    assert offer is not None

    (bravo,) = [c for c in offer.excluded if c.creator_id == ids["Bravo"]]
    assert bravo.findings[0].reason == "Bravo does not work with betting brands"
    assert bravo.pricing_mode == "cpm"
    assert bravo.price_build is not None and bravo.price_build.category_factor == 1.8
    assert bravo.price_eur > 0
    for tier in (offer.tier1, offer.tier2):
        assert ids["Bravo"] not in [c.creator_id for c in tier.creators]
    included = [c.price_eur for c in offer.tier1.creators if c.included]
    assert offer.tier1.total_eur == offer_total(included)


def test_offer_saved_with_premium_field_still_loads() -> None:  # Review Focus 4
    data = fixture_as_json("offer")
    for c in data["tier1"]["creators"]:
        c.pop("price_build", None)
        c["premium"] = {
            "base_fee_eur": 15000,
            "category": "betting",
            "category_factor": 1.8,
            "partner_factor": 1.0,
        }
    offer = Offer.model_validate(data)
    assert offer.tier1.creators
    assert all(c.price_build is None for c in offer.tier1.creators)
    assert offer.tier1.creators[0].price_eur == data["tier1"]["creators"][0]["price_eur"]


def test_run_saves_offer_when_a_concepts_call_is_late(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = seed_run(conn, org)
    seed_profiles(conn, ids["Alpha"], ids["Bravo"])
    monkeypatch.setattr(inbound, "RUN_TIMEOUT_S", inbound.CONCEPTS_MARGIN_S + 3.0)
    release = threading.Event()

    def slow_for_alpha(system: str) -> None:
        if "Alpha" in system:
            release.wait(8)

    try:
        events = collect_with(org.id, run_request(), ConceptClient(before=slow_for_alpha))
    finally:
        release.set()

    offer = saved_offer(conn, org, events)
    by_id = {c.creator_id: c for c in offer.tier1.creators}
    assert by_id[ids["Alpha"]].concepts == []
    assert len(by_id[ids["Bravo"]].concepts) == 3
    assert "concepts unavailable: timed out (Alpha)" in _detail_of(events, "generate_concepts")


# --- Tier 1 count and "why this creator" (#159) ---------------------------------------------


def test_assemble_text_counts_included_creators_only(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)  # Alpha €1,000, Bravo €500, Selly blocked
    events = collect(org.id, run_request(budget_eur=1000))
    offer = saved_offer(conn, org, events)
    included = [c for c in offer.tier1.creators if c.included]
    over = [c for c in offer.tier1.creators if not c.included]
    assert (len(included), len(over)) == (1, 1)
    assert _detail_of(events, "assemble_offer") == (
        f"1 creator in Tier 1 · 1 over budget · {len(offer.excluded)} excluded"
        f" · total €{offer.tier1.total_eur:,.2f}"
    )


def test_why_only_on_included_creators_and_bench_reason_kept(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    offer = saved_offer(conn, org, collect(org.id, run_request(budget_eur=1000)))
    included = [c for c in offer.tier1.creators if c.included]
    benched = [c for c in offer.tier1.creators if not c.included]
    assert included and benched
    assert all(1 <= len(c.why) <= 2 for c in included)
    # a benched creator keeps its bench reason and shows no "why" that would contradict it
    assert all(c.why == [] and c.bench_reason is not None for c in benched)
    assert offer.excluded and all(c.why == [] for c in offer.excluded)


def test_assemble_text_counts_benched_by_their_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_run(conn, org)
    events = collect(org.id, run_request(budget_eur=1000))
    offer = saved_offer(conn, org, events)
    reasons = [c.bench_reason for c in offer.tier1.creators if not c.included]
    text = _detail_of(events, "assemble_offer")
    assert text.startswith("1 creator in Tier 1")
    if reasons == ["over_budget"]:
        assert "1 over budget" in text and "weak fit" not in text
    # the same text, built from rows where the benched are weak fits and not needed
    from app.graphs.inbound import _assemble_detail  # pyright: ignore[reportPrivateUsage]

    rows = [
        c.model_copy(update={"included": False, "bench_reason": r})
        for c, r in zip(
            offer.tier1.creators * 3, ["weak_fit", "weak_fit", "not_needed"], strict=False
        )
    ]
    fake = offer.model_copy(update={"tier1": offer.tier1.model_copy(update={"creators": rows})})
    out = _assemble_detail({}, {"offer": fake})  # type: ignore[typeddict-item, arg-type]
    assert "2 weak fit" in out and "1 not needed" in out and "over budget" not in out
    assert out.startswith("0 creators in Tier 1")
