from datetime import UTC, date, datetime, timedelta

from app.models.schemas import Exposure, ExposureType, Finding
from app.services.severity import (
    AskingBrand,
    creator_severity,
    excluded_categories,
    matching_exclusion,
    severity,
)

TODAY = date(2026, 12, 12)
PEPSI = AskingBrand("Pepsi", ("Pepsi Max",), ("Coca-Cola",), 60, ("alcohol",))


def exp(
    type_: ExposureType,
    brand: str,
    category: str,
    days_ago: int,
    confidence: float | None = None,
) -> Exposure:
    posted = datetime(2026, 12, 12, 12, 0) - timedelta(days=days_ago)
    return Exposure(
        id=1,
        creator_id=1,
        creator_name="Selly",
        content_item_id=1,
        brand=brand,
        category=category,
        exposure_type=type_,
        platform="tiktok",
        post_url="https://www.tiktok.com/@selly/video/1",
        posted_at=posted,
        evidence_url="https://www.tiktok.com/@selly/video/1",
        confidence=confidence,
    )


def sev(exposure: Exposure, asking: AskingBrand = PEPSI) -> Finding | None:
    return severity(exposure, asking, TODAY)


def test_competitor_paid_inside_cooldown_is_hard_block() -> None:
    for days in (0, 59, 60):
        e = exp("paid_ad", "Coca-Cola", "soft_drinks", days)
        finding = sev(e)
        assert finding is not None
        assert finding.severity == "hard_block", days
        assert finding.exposure == e
    reason = sev(exp("paid_ad", "Coca-Cola", "soft_drinks", 4))
    assert reason is not None
    assert reason.reason == "Paid Coca-Cola post 4 days ago, inside the 60-day cooldown"


def test_competitor_paid_after_cooldown_is_clean_with_note() -> None:
    finding = sev(exp("paid_ad", "Coca-Cola", "soft_drinks", 61))
    assert finding is not None
    assert finding.severity == "clean"
    assert "cooldown has ended" in finding.reason


def test_same_brand_paid_is_prior_partner() -> None:
    old = sev(exp("paid_ad", "Pepsi", "soft_drinks", 400))
    assert old is not None and old.severity == "prior_partner"
    variant = sev(exp("paid_ad", "pepsi max", "soft_drinks", 3))
    assert variant is not None and variant.severity == "prior_partner"


def test_competitor_organic_or_audio_within_90_is_soft_warning() -> None:
    for type_ in ("organic_visual", "audio_mention"):
        finding = sev(exp(type_, "Coca-Cola", "soft_drinks", 90))
        assert finding is not None and finding.severity == "soft_warning", type_
        assert sev(exp(type_, "Coca-Cola", "soft_drinks", 91)) is None


def test_safety_risk_matching_exclusion() -> None:
    hard = sev(exp("safety_risk", "Ursus", "beer", 180, confidence=0.8))
    assert hard is not None and hard.severity == "hard_block"
    assert hard.reason == "Safety risk matching the exclusion 'alcohol', 180 days ago"
    low = sev(exp("safety_risk", "Ursus", "beer", 10, confidence=0.79))
    assert low is not None and low.severity == "soft_warning"
    unknown = sev(exp("safety_risk", "Ursus", "beer", 10, confidence=None))
    assert unknown is not None and unknown.severity == "soft_warning"
    assert sev(exp("safety_risk", "Ursus", "beer", 181, confidence=0.9)) is None
    assert sev(exp("safety_risk", "Superbet", "betting", 10, confidence=0.9)) is None


def test_unrelated_brand_is_not_relevant() -> None:
    assert sev(exp("paid_ad", "Glovo", "food_delivery", 4)) is None


def test_one_exposure_differs_by_asking_brand() -> None:
    e = exp("paid_ad", "Coca-Cola", "soft_drinks", 4)
    pepsi = sev(e, PEPSI)
    coke = sev(e, AskingBrand("Coca-Cola", (), ("Pepsi",), 60, ()))
    glovo = sev(e, AskingBrand("Glovo", (), ("Bolt Food", "Wolt"), 60, ()))
    assert pepsi is not None and pepsi.severity == "hard_block"
    assert coke is not None and coke.severity == "prior_partner"
    assert glovo is None


def test_brand_names_fold() -> None:
    for name in ("COCA-COLA", "coca-cola"):
        finding = sev(exp("paid_ad", name, "soft_drinks", 4))
        assert finding is not None and finding.severity == "hard_block", name


def test_future_dated_post_counts_as_today() -> None:
    finding = sev(exp("paid_ad", "Coca-Cola", "soft_drinks", -1))
    assert finding is not None and finding.severity == "hard_block"
    assert "0 days ago" in finding.reason


def test_age_uses_the_local_day_of_an_aware_timestamp() -> None:
    e = exp("paid_ad", "Coca-Cola", "soft_drinks", 0).model_copy(
        update={"posted_at": datetime(2026, 10, 13, 12, 0, tzinfo=UTC)}
    )
    finding = sev(e)
    assert finding is not None and finding.severity == "hard_block"
    assert "60 days ago" in finding.reason


def test_creator_severity_takes_the_worst() -> None:
    prior = Finding(severity="prior_partner", reason="p")
    soft = Finding(severity="soft_warning", reason="s")
    hard = Finding(severity="hard_block", reason="h")
    clean_note = Finding(severity="clean", reason="c")
    assert creator_severity([]) == "clean"
    assert creator_severity([prior, soft]) == "soft_warning"
    assert creator_severity([clean_note, hard, prior]) == "hard_block"


def test_excluded_categories() -> None:
    assert excluded_categories(["Alcohol", "gambling", "beer", "explicit_language"]) == {
        "alcohol",
        "beer",
        "spirits",
        "wine",
        "gambling",
        "betting",
        "explicit_language",
        "explicit",
    }


def test_exclusion_tag_matches_its_own_category() -> None:
    assert matching_exclusion("alcohol", ["alcohol"]) == "alcohol"
    assert matching_exclusion("beer", ["alcohol"]) == "alcohol"
    assert matching_exclusion("gambling", ["gambling"]) == "gambling"
    finding = sev(exp("safety_risk", "Alcohol", "alcohol", 10, 0.9))
    assert finding is not None
    assert finding.severity == "hard_block"


# --- Layer 3 risks against the brief's exclusion tags (I2) --------------------------------

# The tags `parse_brief.md` can emit for each Layer 3 risk category (`RiskCategory`).
BRIEF_TAGS: dict[str, tuple[str, ...]] = {
    "alcohol": ("alcohol",),
    "gambling": ("gambling",),
    "crypto": ("crypto",),
    "tobacco": ("tobacco", "smoking", "vaping"),
    "explicit": ("explicit_language", "explicit"),
    "dangerous_driving": ("driving", "dangerous_driving"),
}


def test_every_layer3_risk_has_a_brief_tag() -> None:
    from typing import get_args

    from app.services.detection import RiskCategory

    assert set(BRIEF_TAGS) == set(get_args(RiskCategory)) - {"other"}


def test_every_layer3_risk_can_trigger_a_block_or_warning() -> None:
    for risk, tags in BRIEF_TAGS.items():
        for tag in tags:
            asking = AskingBrand("Pepsi", (), (), 60, (tag,))
            hard = sev(exp("safety_risk", "Risk", risk, 10, 0.9), asking)
            soft = sev(exp("safety_risk", "Risk", risk, 10, 0.6), asking)
            assert hard is not None and hard.severity == "hard_block", (risk, tag)
            assert soft is not None and soft.severity == "soft_warning", (risk, tag)
            assert matching_exclusion(risk, [tag]) == tag


def test_unrelated_exclusion_does_not_match_a_layer3_risk() -> None:
    assert matching_exclusion("dangerous_driving", ["alcohol", "tobacco"]) is None
    assert matching_exclusion("other", ["driving", "explicit_language"]) is None


def test_out_of_catalog_exposure_never_raises_a_severity() -> None:  # I1
    e = exp("paid_ad", "Coca-Cola", "soft_drinks", 5).model_copy(update={"in_catalog": False})
    assert sev(e) is None
    own = exp("paid_ad", "Pepsi", "soft_drinks", 5).model_copy(update={"in_catalog": False})
    assert sev(own) is None
