from app.models.schemas import Audience, ScoreParts
from app.services.match_score import (
    AUDIENCE_FIT_WEIGHT,
    CATEGORY_AFFINITY_WEIGHT,
    MOMENTUM_WEIGHT,
    TONE_FIT_WEIGHT,
    match_score,
    why_reasons,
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
    # points: audience 0.24, momentum 0.05, category 0.18, tone 0.1425
    why = why_reasons(parts, YOUNG_RO, ["18-24", "25-34"], ["RO"], rank=1, total=5)
    assert why == [
        "Audience fit 60%: 18-24, 25-34, RO",
        "Talks about the brief's topics: 90% affinity",
    ]


def test_why_skips_zero_and_unknown_parts() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=0.0, tone_fit=0.4)
    assert why_reasons(parts, None, [], [], rank=2, total=5) == ["Tone fits the brief: 40%"]


def test_why_names_only_the_target_parts_the_audience_reaches() -> None:
    parts = ScoreParts(audience_fit=0.3, engagement_momentum=0.74)
    why = why_reasons(parts, YOUNG_RO, ["25-34", "35+"], ["RO", "MD"], rank=1, total=2)
    assert why == [
        "Momentum 74%: posting and engaging recently",
        "Audience fit 30%: 25-34, RO",
    ]


def test_why_without_any_known_part_gives_the_rank() -> None:
    parts = ScoreParts(audience_fit=None, engagement_momentum=0.0)
    assert why_reasons(parts, None, ["18-24"], ["RO"], rank=3, total=12) == [
        "Ranked #3 of 12 candidates"
    ]
