from app.models.schemas import ScoreParts
from app.services.match_score import (
    AUDIENCE_FIT_WEIGHT,
    CATEGORY_AFFINITY_WEIGHT,
    MOMENTUM_WEIGHT,
    TONE_FIT_WEIGHT,
    match_score,
)


def test_weights_are_the_plan_weights() -> None:
    assert (AUDIENCE_FIT_WEIGHT, MOMENTUM_WEIGHT, CATEGORY_AFFINITY_WEIGHT, TONE_FIT_WEIGHT) == (
        0.40,
        0.25,
        0.20,
        0.15,
    )


def test_full_score_matches_hand_calculation() -> None:
    parts = ScoreParts(
        audience_fit=0.8, engagement_momentum=0.5, category_affinity=0.6, tone_fit=0.9
    )
    # 0.40 × 0.8 + 0.25 × 0.5 + 0.20 × 0.6 + 0.15 × 0.9 = 0.32 + 0.125 + 0.12 + 0.135 = 0.70
    assert match_score(parts) == 0.7


def test_missing_parts_drop_out_of_weights() -> None:
    parts = ScoreParts(audience_fit=0.8, engagement_momentum=0.4)
    # (0.32 + 0.10) / 0.65
    assert match_score(parts) == 0.6462


def test_unknown_audience_counts_half() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=1.0, category_affinity=1.0)
    # (0.40 × 0.5 + 0.25 × 1.0 + 0.20 × 1.0) / 0.85
    assert match_score(parts) == round(0.65 / 0.85, 4)
