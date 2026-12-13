from app.models.schemas import Audience, ScoreParts
from app.services.match_score import (
    AUDIENCE_FIT_WEIGHT,
    BRAND_FIT_WEIGHT,
    CATEGORY_AFFINITY_WEIGHT,
    MOMENTUM_WEIGHT,
    TONE_FIT_WEIGHT,
    match_score,
    why_reasons,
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


# --- "Why this creator" (#159) -------------------------------------------------------------

YOUNG_RO = Audience(
    source="estimated",
    age_band_shares={"13-17": 0.05, "18-24": 0.5, "25-34": 0.35, "35+": 0.1},
    country_shares={"RO": 0.85, "MD": 0.05, "OTHER": 0.1},
    language_mix={},
)


def test_why_takes_the_two_parts_with_the_most_weighted_points() -> None:
    parts = ScoreParts(
        audience_fit=0.6, engagement_momentum=0.2, category_affinity=0.9, tone_fit=0.95
    )
    # points: audience 0.18, momentum 0.03, category 0.09, tone 0.095
    why = why_reasons(parts, None, YOUNG_RO, ["18-24", "25-34"], ["RO"], rank=1, total=5)
    assert why == [
        "Audience fit 60%: 18-24, 25-34, RO",
        "Tone fits the brief: 95%",
    ]


def test_why_skips_zero_and_unknown_parts() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=0.0, tone_fit=0.4)
    assert why_reasons(parts, None, None, [], [], rank=2, total=5) == ["Tone fits the brief: 40%"]


def test_why_names_only_the_target_parts_the_audience_reaches() -> None:
    parts = ScoreParts(audience_fit=0.3, engagement_momentum=0.74)
    why = why_reasons(parts, None, YOUNG_RO, ["25-34", "35+"], ["RO", "MD"], rank=1, total=2)
    assert why == [
        "Momentum 74%: posting and engaging recently",
        "Audience fit 30%: 25-34, RO",
    ]


def test_why_without_any_known_part_gives_the_rank() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=0.0)
    assert why_reasons(parts, None, None, ["18-24"], ["RO"], rank=3, total=12) == [
        "Ranked #3 of 12 candidates"
    ]


def test_why_includes_brand_fit_when_rated_without_repeating_its_sentence() -> None:
    parts = ScoreParts(audience_fit=0.5, engagement_momentum=0.3, brand_fit=0.9)
    # points: brand fit 0.315, audience 0.15, momentum 0.045
    why = why_reasons(parts, 9, YOUNG_RO, ["18-24"], ["RO"], rank=1, total=4)
    assert why == ["Brand fit 9/10", "Audience fit 50%: 18-24, RO"]


def test_why_leaves_brand_fit_out_when_unknown_not_zero() -> None:
    # the run scores an unrated creator at a neutral 0.5, but its card shows brand fit unknown
    parts = ScoreParts(audience_fit=0.5, engagement_momentum=0.3, brand_fit=0.5)
    why = why_reasons(parts, None, YOUNG_RO, ["18-24"], ["RO"], rank=1, total=4)
    assert not any("Brand fit" in r or "0/10" in r for r in why)


def test_why_labels_a_default_target() -> None:
    parts = ScoreParts(audience_fit=0.6)
    why = why_reasons(
        parts, None, YOUNG_RO, ["18-24"], ["RO"], rank=1, total=2, target_default="beauty"
    )
    assert why == [
        "Audience fit 60%: 18-24, RO (default for beauty, not the brand's measured audience)"
    ]
