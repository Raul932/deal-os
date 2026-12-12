from app.models.schemas import ScoreParts
from app.services.match_score import (
    AUDIENCE_FIT_WEIGHT,
    BRAND_FIT_WEIGHT,
    CATEGORY_AFFINITY_WEIGHT,
    MOMENTUM_WEIGHT,
    TONE_FIT_WEIGHT,
    match_score,
)


def test_weights_are_the_plan_weights() -> None:
    assert (
        BRAND_FIT_WEIGHT,
        AUDIENCE_FIT_WEIGHT,
        MOMENTUM_WEIGHT,
        CATEGORY_AFFINITY_WEIGHT,
        TONE_FIT_WEIGHT,
    ) == (0.35, 0.30, 0.15, 0.10, 0.10)


def test_full_score_matches_hand_calculation() -> None:
    parts = ScoreParts(
        audience_fit=0.8, engagement_momentum=0.5, category_affinity=0.6, tone_fit=0.9
    )
    # (0.30 × 0.8 + 0.15 × 0.5 + 0.10 × 0.6 + 0.10 × 0.9) / 0.65
    # = (0.24 + 0.075 + 0.06 + 0.09) / 0.65 = 0.465 / 0.65
    assert match_score(parts) == 0.7154


def test_missing_parts_drop_out_of_weights() -> None:
    parts = ScoreParts(audience_fit=0.8, engagement_momentum=0.4)
    # (0.24 + 0.06) / 0.45
    assert match_score(parts) == 0.6667


def test_unknown_audience_counts_half() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=1.0, category_affinity=1.0)
    # (0.30 × 0.5 + 0.15 × 1.0 + 0.10 × 1.0) / 0.55
    assert match_score(parts) == round(0.40 / 0.55, 4)


def test_brand_fit_is_the_largest_part() -> None:
    parts = ScoreParts(audience_fit=0.8, engagement_momentum=0.4, brand_fit=1.0)
    assert match_score(parts) == 0.8125  # (0.30*0.8 + 0.15*0.4 + 0.35*1.0) / 0.80


def test_all_five_parts_at_half_score_half() -> None:
    parts = ScoreParts(
        audience_fit=0.5,
        engagement_momentum=0.5,
        brand_fit=0.5,
        category_affinity=0.5,
        tone_fit=0.5,
    )
    assert match_score(parts) == 0.5
