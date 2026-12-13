import pytest
from pydantic import ValidationError

from app.config import SCORE_PART_KEYS, OpportunityScoreConfig, load_categories, load_pricing
from app.services.pricing import (
    brand_factor,
    budget_recovery_totals,
    build_budget,
    cast_reach_factor,
    category_factor,
    category_part,
    cents,
    counter_budget,
    cpm_base,
    creator_cpm,
    creator_price,
    creator_tier,
    effective_cpm,
    estimated_post_views,
    internal_asset_price,
    offer_price,
    offer_total,
    partner_factor,
    premium_price,
    slot_price,
    spend_floor,
    tier2_cap,
)


def test_internal_asset_price_rounds_half_up() -> None:
    assert internal_asset_price(2.675) == 2.68


def test_tier2_cap() -> None:
    cfg = load_pricing().model_copy(update={"tier2_budget_multiplier": 2.2})
    assert tier2_cap(40000, cfg) == 88000.0
    assert tier2_cap(333.33, cfg) == cents(733.326) == 733.33


def test_creator_price_by_tier() -> None:
    cases = [
        (30_000, "micro", 8, 240.00),
        (85_000, "mid", 10, 850.00),
        (600_000, "top", 14, 8_400.00),
    ]
    for views, tier, cpm, price in cases:
        assert creator_tier(views) == tier
        assert creator_cpm(views, None) == cpm
        assert creator_price(views, creator_cpm(views, None)) == price


def test_tier_boundaries() -> None:
    assert creator_tier(49_999) == "micro"
    assert creator_tier(50_000) == "mid"
    assert creator_tier(499_999) == "mid"
    assert creator_tier(500_000) == "top"


def test_creator_own_cpm_wins_and_rounds_half_up() -> None:
    cpm = creator_cpm(1_234_567, 12.5)
    assert cpm == 12.5
    assert creator_price(1_234_567, cpm) == 15_432.09  # 15432.0875
    assert cents(0.125) == 0.13
    assert cents(2.675) == 2.68


def test_slot_price() -> None:
    assert cast_reach_factor(2_000_000) == 1.5
    assert slot_price("film", "hero", 2_000_000) == 36_000.00


def test_slot_price_reach_factor_is_capped() -> None:
    assert cast_reach_factor(6_000_000) == 2.0
    assert slot_price("youtube_show", "prop", 6_000_000) == 10_000.00
    assert cast_reach_factor(None) == 1.0
    assert slot_price("music_video", "subtle", None) == 3_000.00


def test_offer_total() -> None:
    assert offer_total([850.00, 15_432.09, 36_000.00]) == 52_282.09


def test_unknown_production_type_raises_key_error() -> None:
    with pytest.raises(KeyError):
        slot_price("podcast", "hero", None)


def test_cents_rounds_the_decimal_as_written() -> None:
    # Binary floats would give 1.00, 0.28 and 10.07: the backend is the only place that rounds.
    assert cents(1.005) == 1.01
    assert cents(0.285) == 0.29
    assert cents(10.075) == 10.08


def test_budget_recovery_totals() -> None:
    assert budget_recovery_totals(250000, [15000, 15000, 30000]) == (60000.0, 24.0)
    assert budget_recovery_totals(3, [1]) == (1.0, 33.3)
    assert budget_recovery_totals(0, [100]) == (100.0, 0.0)
    assert budget_recovery_totals(1000, []) == (0.0, 0.0)


@pytest.mark.parametrize(
    ("spend", "budget"),
    [
        (0, 1000),
        (1000, 1000),
        (1120.58, 2500),
        (2500.01, 5000),
        (4999.99, 5000),
        (5000, 5000),
        (5000.01, 10000),
        (18_340, 25000),
        (100_000, 100000),
        (100_000.01, 200000),
        (250_000, 300000),
    ],
)
def test_counter_budget_rounds_up_to_a_step(spend: float, budget: float) -> None:
    assert counter_budget(spend) == budget


def test_counter_budget_steps_come_from_config() -> None:
    cfg = load_pricing().model_copy(update={"counter_budget_steps": [1000.0, 3000.0]})
    assert counter_budget(2000, cfg) == 3000
    assert counter_budget(7000, cfg) == 9000


@pytest.mark.parametrize(
    ("spend", "tier", "budget"),
    [
        (1120.58, "mid", 2500),  # Borotalco: under the mid floor, so the floor's step
        (None, "low", 1000),  # unknown spend: the tier floor
        (None, "high", 5000),
        (400, "high", 5000),
        (2600, "low", 5000),  # above the floor: the step at or above the spend
        (7000, "mid", 10000),
    ],
)
def test_build_budget_is_the_step_of_spend_or_tier_floor(
    spend: float | None, tier: str, budget: float
) -> None:
    assert build_budget(spend, tier) == budget


def test_build_budget_floor_comes_from_config() -> None:
    cfg = load_pricing().model_copy(update={"radar_spend_floor_eur": {"mid": 9000.0}})
    assert build_budget(100, "mid", cfg) == 10000


def test_premium_price_hand_calculations() -> None:
    assert premium_price(15000, "betting", False) == 27000.00
    assert premium_price(15000, "energy_drinks", False) == 17250.00
    assert premium_price(15000, "soft_drinks", True) == 13500.00  # 15000 × 1.0 × 0.9
    assert premium_price(15000, "coffee", False) == 15000.00  # no factor: default
    assert premium_price(15000, None, False) == 15000.00


def test_brand_factor_combines_category_and_partner() -> None:
    assert category_factor("beer") == 1.4
    assert partner_factor(False) == 1.0
    assert brand_factor("betting", True) == pytest.approx(1.62)


def test_premium_price_multiplies_in_decimals() -> None:
    cfg = load_pricing()
    cfg = cfg.model_copy(
        update={
            "brand_factor": cfg.brand_factor.model_copy(update={"by_category": {"beer": 1.005}})
        }
    )
    assert premium_price(1, "beer", False, cfg) == 1.01  # float math gives 1.00


def test_brand_factor_categories_are_shared_categories() -> None:
    assert set(load_pricing().brand_factor.by_category) <= set(load_categories())


def test_effective_cpm() -> None:
    assert effective_cpm(15000, 100_000) == 150.0
    assert effective_cpm(15000, 55_750) == 269.06
    assert effective_cpm(100, 0) == 0.0


def test_estimated_post_views_from_followers() -> None:  # #114
    cfg = load_pricing()
    assert cfg.instagram_reach_rate == {"post": 0.10, "story": 0.05}
    assert estimated_post_views(12_000, is_story=False) == 1_200
    assert estimated_post_views(12_000, is_story=True) == 600
    assert estimated_post_views(0, is_story=False) == 0
    assert estimated_post_views(15, is_story=True) == 1  # rounded half up


def test_offer_price_hand_calculations() -> None:
    assert offer_price(25000, 5.0, 1.0) == 125000.00
    assert offer_price(25000, 5.0, 0.9) == 112500.00
    assert offer_price(200000 / 1000 * 10, 1.8, 1.0) == 3600.00
    assert offer_price(19709 / 1000 * 8, 1.8, 1.0) == 283.81


@pytest.mark.parametrize(
    ("base", "category_factor", "partner_factor", "price"),
    [
        (25000, 5.0, 0.9, 112500.00),
        (4000, 1.0, 1.0, 4000.00),
        (1250, 1.8, 0.9, 2025.00),
        (33.35, 1.5, 1.0, 50.03),  # 50.025 exactly: half-up once
        (5000, 1.8, 0.9, 8100.00),  # a fee edit: fee x the run's multipliers
    ],
)
def test_offer_price_matches_the_frontend(
    base: float, category_factor: float, partner_factor: float, price: float
) -> None:
    """The same cases as `offerPriceCents` in `frontend/lib/pricing.test.ts`."""
    assert offer_price(base, category_factor, partner_factor) == price


@pytest.mark.parametrize("base", [55750 / 1000 * 10, 2.675, 1.005, 19709 / 1000 * 8])
def test_offer_price_at_one_is_cents(base: float) -> None:
    assert offer_price(base, 1.0, 1.0) == cents(base)


def test_cpm_base_is_exact_and_unrounded() -> None:
    assert cpm_base(200000, 10.0) == 2000.0
    assert cpm_base(19709, 8.0) == 157.672
    assert cpm_base(1, 2.5) == 0.0025
    assert offer_price(cpm_base(19709, 8.0), 1.8, 1.0) == 283.81


def test_category_part_sources() -> None:
    cfg = load_pricing()
    assert category_part("betting", {"betting": 5.0}, cfg) == (5.0, "creator")
    assert category_part("betting", {}, cfg) == (1.8, "org")
    assert category_part("soft_drinks", {"betting": 5.0}, cfg) == (1.0, "default")
    assert category_part(None, {"betting": 5.0}, cfg) == (1.0, "default")


# R1 (#158): Radar score weights and spend floor


def _score_cfg(**weights: float) -> dict[str, object]:
    base = {
        "recency": 0.25,
        "paid_posts": 0.20,
        "creators": 0.15,
        "views": 0.15,
        "budget_tier": 0.15,
        "contact": 0.10,
    }
    base.update(weights)
    return {"weights": base, "paid_posts_cap": 5, "creators_cap": 3, "views_reference": 500000}


def test_spend_floor_per_tier() -> None:
    assert [spend_floor(t) for t in ("low", "mid", "high")] == [1000.0, 2500.0, 5000.0]


def test_score_weights_sum_to_one() -> None:
    weights = load_pricing().opportunity_score.weights
    assert set(weights) == set(SCORE_PART_KEYS)
    assert sum(weights.values()) == pytest.approx(1.0)


def test_score_weights_must_sum_to_one() -> None:
    with pytest.raises(ValidationError):
        OpportunityScoreConfig.model_validate(_score_cfg(recency=0.5))


def test_score_weights_need_every_key() -> None:
    cfg = _score_cfg(recency=0.35)
    weights = cfg["weights"]
    assert isinstance(weights, dict)
    del weights["contact"]
    with pytest.raises(ValidationError):
        OpportunityScoreConfig.model_validate(cfg)


def test_paid_posts_weight_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        OpportunityScoreConfig.model_validate(_score_cfg(paid_posts=0.0, recency=0.45))
