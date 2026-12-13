import asyncio
import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import pytest

from app.api import mocks
from app.api.mocks import mock, mock_events, mock_list
from app.config import MOCKS_DIR
from app.models.schemas import (
    AnalyzeUrlEvent,
    ContractDraft,
    CreatorSummary,
    Offer,
    OfferCreator,
    ProductionAnalysis,
    ProofReport,
    RunEvent,
    SharedOffer,
    UrlAnalysis,
)
from app.services.contract import contract_draft
from app.services.offers import (
    current_creators,
    current_total,
    line_roles,
    reach_of,
    shared_offer,
    tracking_of,
)
from app.services.pricing import offer_cpm
from tests.registry import FIXTURES

EVENT_FIXTURES = [
    "events_brief_run",
    "events_production_analyze",
    "events_radar_build",
    "events_analyze_url",
]
PLACEHOLDER_HOSTS = {"example.com", "placehold.co"}


def raw(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def walk(value: Any) -> Iterator[Any]:
    """Every value inside a JSON document, depth first."""
    yield value
    if isinstance(value, dict):
        for item in value.values():  # pyright: ignore[reportUnknownVariableType]
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:  # pyright: ignore[reportUnknownVariableType]
            yield from walk(item)


def test_every_fixture_file_is_registered_and_none_is_missing() -> None:
    assert {p.stem for p in MOCKS_DIR.glob("*.json")} == set(FIXTURES)
    assert len(FIXTURES) == 44


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_validates_against_its_model(name: str) -> None:
    model, is_list = FIXTURES[name]
    if is_list:
        mock_list(name, model)
    else:
        mock(name, model)


def test_list_fixtures_are_not_empty() -> None:
    for name, (model, is_list) in FIXTURES.items():
        if is_list:
            assert mock_list(name, model), name


def test_creators_cover_every_index_status() -> None:
    creators = mock_list("creators", CreatorSummary)
    assert len(creators) == 7
    assert {"ready", "indexing", "failed"} <= {c.index_status for c in creators}
    assert all(c.index_error for c in creators if c.index_status == "failed")
    assert [c.name for c in creators if not c.is_roster] == [
        "Radu Marin (mock)",
        "Elena Voicu (mock)",
    ]


def test_offer_prices_add_up_to_the_cent() -> None:
    offer = mock("offer", Offer)
    for tier in (offer.tier1, offer.tier2):
        for c in tier.creators:
            assert c.price_eur == round(c.median_views_10 / 1000 * c.cpm_eur, 2)
        assert tier.total_eur == round(
            sum(c.price_eur for c in tier.creators if c.included)
            + sum(s.value_eur for s in tier.slots)
            + sum(a.price_eur for a in tier.internal_assets),
            2,
        )
    assert (offer.tier1.total_eur, offer.tier2.total_eur) == (31900, 66900)
    assert offer.parsed_brief.budget_eur is not None
    assert offer.tier1.total_eur <= offer.parsed_brief.budget_eur
    assert [f.severity for c in offer.excluded for f in c.findings] == ["hard_block", "hard_block"]
    severities = {f.severity for c in offer.tier1.creators for f in c.findings}
    assert {"soft_warning", "prior_partner"} <= severities


def test_shared_offer_fixture_is_the_offer_fixture_client_view() -> None:
    offer = mock("offer", Offer)
    shared = mock("shared_offer", SharedOffer)
    assert shared == shared_offer(offer, shared.organization)
    assert shared.tier1_total_eur == current_total(offer) == 29500
    assert "Ioana Radu (mock)" not in {c.name for c in shared.creators}  # removed by a saved edit
    # The reach (#131): the fixture's figures are the backend's.
    assert offer.reach == reach_of(offer)
    assert (shared.projected_views, shared.cpm_eur) == (2_470_000, 11.94)
    # The client's answer (#131): the fixture deal is Sent and not answered.
    assert (shared.answer, shared.can_answer, shared.has_tier2) == (None, True, True)
    # The funnel roles (#131): the fixture's roles are the table's, and the sheet's lines carry
    # them next to the brief's stage.
    assert offer.roles == line_roles(offer)
    assert shared.objective_stage == offer.parsed_brief.objective_stage == "awareness"
    assert [c.role for c in shared.creators] == ["consideration", "awareness", "consideration"]
    assert [s.role for s in shared.slots] == ["consideration"]
    assert [a.role for a in shared.internal_assets] == ["awareness"]


def test_contract_draft_fixture_is_the_offer_fixture_draft() -> None:
    offer = mock("offer", Offer)
    draft = mock("contract_draft", ContractDraft)
    assert draft == contract_draft(offer, draft.organization)
    assert draft.total_eur == current_total(offer) == 29500
    assert draft.exclusivity_line is not None and draft.answer is None


def test_tracking_and_proof_fixtures_are_the_backends() -> None:
    """Part C (#131): the offer fixture's codes and links are `tracking_of`'s, the client view
    carries them, and the proof report's figures are `pricing.py`'s for its creator."""
    offer = mock("offer", Offer)
    shared = mock("shared_offer", SharedOffer)
    assert offer.landing_url is not None and offer.tracking == tracking_of(offer)
    # The client link holds no code or link until the deal is Won.
    assert offer.status == "sent"
    assert [(c.code, c.link) for c in shared.creators] == [(None, None)] * len(shared.creators)
    won = shared_offer(offer.model_copy(update={"status": "won"}), shared.organization)
    assert [(c.code, c.link) for c in won.creators] == [(t.code, t.link) for t in offer.tracking]
    report = mock("proof_report", ProofReport)
    creator = next(c for c in current_creators(offer) if c.creator_id == report.creator_id)
    assert (report.offer_id, report.price_eur) == (offer.id, creator.price_eur)
    assert report.projected_views == creator.median_views_10
    assert report.views is not None
    assert report.actual_cpm_eur == offer_cpm(report.price_eur, report.views) == 12.5
    assert report.projected_cpm_eur == offer_cpm(report.price_eur, report.projected_views) == 10.0
    assert report.sponsor_sentiment is not None and report.creator_sentiment is not None
    assert report.sponsor_sentiment.comments + report.creator_sentiment.comments == report.comments


def test_offer_fixture_has_price_builds_and_a_refusal() -> None:
    offer = mock("offer", Offer)
    creators = [*offer.tier1.creators, *offer.excluded]
    assert all(c.price_build is not None for c in creators)
    premium = [c for c in offer.tier1.creators if c.pricing_mode == "premium"]
    assert len(premium) == 1 and premium[0].price_build is not None
    assert premium[0].price_build.factor_source == "creator"
    assert premium[0].included is False  # over budget: the totals stay 31900 / 66900
    org_default = [
        c for c in offer.tier1.creators if c.price_build and c.price_build.factor_source == "org"
    ]
    assert len(org_default) == 1 and org_default[0].pricing_mode == "cpm"
    refused = [c for c in offer.excluded if c.pricing_mode == "premium"]
    assert len(refused) == 1
    assert refused[0].findings[0].reason.endswith("does not work with soft_drinks brands")


def test_offer_creator_saved_before_premium_loads_as_cpm() -> None:  # Review Focus 5
    raw_creator = {
        k: v
        for k, v in raw("offer")["tier1"]["creators"][0].items()
        if k not in ("pricing_mode", "premium")
    }
    assert OfferCreator.model_validate(raw_creator).pricing_mode == "cpm"


def test_budget_recovery_matches_the_approved_slots() -> None:
    a = mock("production_analysis", ProductionAnalysis)
    # The backend's rule: approved, published, reserved and sold non-internal slots count.
    covered = [s for s in a.slots if s.status in ("approved", "published", "reserved", "sold")]
    assert a.budget_recovery.covered_eur == sum(s.value_eur for s in covered) == 60000
    assert a.budget_recovery.approved_slots == len(covered) == 3
    assert a.budget_recovery.percent == round(60000 / 250000 * 100, 1) == 24.0
    unsafe = {s.scene_number for s in a.scenes if s.safety_flag}
    assert unsafe == {5} and not [s for s in a.slots if s.scene_number in unsafe]
    assert len(a.slots) == 8 and len(a.scenes) == 7
    assert {(s.internal_kind, s.scene_number) for s in a.internal_slots} == {
        ("music_sync", 6),
        ("owned_event", 3),
    }


@pytest.mark.parametrize("name", EVENT_FIXTURES)
def test_event_streams_end_with_the_result_id(name: str) -> None:
    events = mock_list(name, RunEvent)
    assert events[-1].status == "done" and events[-1].result_id == 1
    assert all(e.result_id is None for e in events[:-1])


def test_analyze_url_last_event_carries_the_result() -> None:
    events = mock_list("events_analyze_url", AnalyzeUrlEvent)
    assert isinstance(events[-1].result, UrlAnalysis)
    assert all(e.result is None for e in events[:-1])


def test_mock_urls_point_only_at_placeholder_hosts() -> None:  # Decision 7
    for name in FIXTURES:
        for value in walk(raw(name)):
            if isinstance(value, str) and value.startswith("http"):
                assert urlparse(value).hostname in PLACEHOLDER_HOSTS, (name, value)


def test_mock_creator_names_say_mock() -> None:  # Decision 7
    checked = 0
    for name in FIXTURES:
        for value in walk(raw(name)):
            if not isinstance(value, dict):
                continue
            obj: dict[str, Any] = value  # pyright: ignore[reportUnknownVariableType]
            if "creator_name" in obj:
                assert obj["creator_name"].endswith(" (mock)"), (name, obj["creator_name"])
                checked += 1
            if "name" in obj and ("creator_id" in obj or "handles" in obj):
                assert obj["name"].endswith(" (mock)"), (name, obj["name"])
                checked += 1
    assert checked > 0


def test_mock_events_yields_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mocks, "STUB_EVENT_DELAY_S", 0)

    async def collect() -> list[RunEvent]:
        return [e async for e in mock_events("events_brief_run", RunEvent)]

    assert asyncio.run(collect()) == mock_list("events_brief_run", RunEvent)


def test_unknown_fixture_raises_file_not_found() -> None:
    with pytest.raises(FileNotFoundError):
        mock("no_such_fixture", Offer)


def test_analyze_url_mock_has_text_detections_and_the_real_steps() -> None:
    events = mock_list("events_analyze_url", AnalyzeUrlEvent)
    result = events[-1].result
    assert result is not None and result.text_detections
    assert events[-1].step == "save_analysis"
    assert "detect_text" in [e.step for e in events]


def test_analyze_url_mock_has_an_ad_verdict_with_a_brand_outside_the_catalog() -> None:
    events = mock_list("events_analyze_url", AnalyzeUrlEvent)
    result = events[-1].result
    assert result is not None and result.ad is not None and result.on_roster
    assert result.ad.verdict == "ad"
    outside = [b for b in result.ad.brands if not b.in_catalog]
    assert outside and outside[0].evidence[0].source == "speech"
    assert "detect_ad" in [e.step for e in events]
