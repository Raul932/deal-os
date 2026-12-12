import sqlite3
from collections.abc import Collection, Sequence
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import SEED_DIR
from app.models.schemas import DetectionKind, Organization
from app.services.contact_sheet import frame_times
from app.services.detection import (
    PLATFORM_SIGNAL,
    PLATFORM_SIGNALS,
    Brand,
    BrandTerm,
    Detection,
    DisclosureTerm,
    MatchMode,
    RiskCategory,
    VisualFinding,
    VisualFindings,
    VisualOverride,
    VisualResult,
    detect_post,
    detect_unknown_brand,
    find_disclosures,
    fold,
    load_brand_terms,
    load_disclosure_terms,
    load_visual_overrides,
    org_brands,
    post_text,
    resolve_brand,
    shown_visual,
    visual_exposures,
)
from app.services.llm import load_prompt
from app.services.orgs import import_sponsors_csv
from app.services.severity import matching_exclusion


def _brand(name: str, category: str, *terms: tuple[str, MatchMode]) -> Brand:
    return Brand(name, category, tuple(BrandTerm(name, t, m) for t, m in terms))


BRANDS = [
    _brand("Glovo", "food_delivery", ("Glovo", "word")),
    _brand("Lidl", "grocery_retail", ("Lidl", "word"), ("lidlromania", "word")),
    _brand("eMAG", "ecommerce", ("eMAG", "word")),
    _brand("Coca-Cola", "soft_drinks", ("Coca-Cola", "word")),
    _brand("Hell", "energy_drinks", ("hell", "tag"), ("Hell Energy", "word")),
    _brand("Apple", "smartphones", ("Apple", "case"), ("Apple Music", "exclude")),
    _brand("Bolt", "ride_hailing", ("Bolt", "case")),
    _brand("Bolt Food", "food_delivery", ("Bolt Food", "word")),
    _brand("Wolt", "food_delivery", ("Wolt", "word")),
    _brand("Orange", "telecom", ("Orange", "case")),
    _brand("ING", "banking", ("ING", "case")),
]

DISCLOSURES = [
    DisclosureTerm("#ad", "strong", "anywhere"),
    DisclosureTerm("colaborare plătită", "strong", "anywhere"),
    DisclosureTerm("publicitate", "strong", "label"),
    DisclosureTerm("cod de reducere", "weak", "anywhere"),
]


def _detect(text: str, is_sponsored: bool = False) -> list[Detection]:
    return detect_post(text, is_sponsored, BRANDS, DISCLOSURES)


def _names(text: str, is_sponsored: bool = False) -> list[str]:
    return [d.brand for d in _detect(text, is_sponsored)]


def test_brand_and_strong_term_is_paid() -> None:
    [d] = _detect("Comandă acum pe Glovo! #ad")
    assert (d.brand, d.category, d.confidence) == ("Glovo", "food_delivery", 0.9)
    assert "Glovo" in d.matched_text
    assert d.matched_text.endswith("[#ad]")


def test_brand_and_is_sponsored_is_paid() -> None:
    [d] = _detect("Noul meu favorit @lidlromania", is_sponsored=True)
    assert (d.brand, d.confidence) == ("Lidl", 0.95)
    assert d.matched_text.endswith(f"[{PLATFORM_SIGNAL}]")


def test_signal_names_platform() -> None:
    [d] = detect_post("Comandă pe Glovo", True, BRANDS, DISCLOSURES, platform="instagram")
    assert d.matched_text.endswith("[Instagram paid partnership]")
    [y] = detect_post("Comandă pe Glovo", True, BRANDS, DISCLOSURES, platform="youtube")
    assert y.matched_text.endswith("[YouTube paid promotion]")
    assert PLATFORM_SIGNALS["tiktok"] == PLATFORM_SIGNAL == "TikTok paid partnership"


def test_weak_term_needs_brand_on_same_line() -> None:
    [d] = _detect("cod de reducere ANDA10 la eMAG")
    assert (d.brand, d.confidence) == ("eMAG", 0.6)
    assert _detect("cod de reducere ANDA10\nAm fost la eMAG ieri") == []
    assert _detect("cod de reducere ANDA10") == []


def test_highest_signal_wins() -> None:
    [d] = _detect("cod de reducere la eMAG #ad", is_sponsored=True)
    assert d.confidence == 0.95


def test_brand_without_signal_is_never_paid() -> None:
    assert _detect("Mulțumesc Coca-Cola pentru vară 🔥") == []


def test_sponsored_without_brand_gives_nothing() -> None:
    assert _detect("Am încercat noul magazin din cartier", is_sponsored=True) == []


def test_common_words() -> None:
    assert _names("what the hell #ad") == []
    assert _names("#hell e băutura mea #ad") == ["Hell"]
    assert _names("Listen on Apple Music #ad") == []
    assert _names("Bolt Food te duce #ad") == ["Bolt Food"]


def test_ad_inside_longer_hashtag() -> None:
    assert _detect("#adorpewolt cu Wolt") == []
    assert _names("#adorpewolt cu Wolt colaborare plătită") == ["Wolt"]
    assert find_disclosures("#adidas #adorpewolt", DISCLOSURES) == []


def test_diacritics_both_forms() -> None:
    comma = "colaborare plătită cu Orange"
    plain = "colaborare platita cu Orange"
    cedilla = "colaborare plătiţă cu Orange"
    for text in (comma, plain, cedilla):
        assert _names(text) == ["Orange"], text
    [d] = _detect(comma)
    assert "plătită" in d.matched_text


def test_case_mode() -> None:
    assert _names("Card ING #ad") == ["ING"]
    assert _names("going out #ad") == []
    assert _names("ing #ad") == []


def test_label_term() -> None:
    assert _names("Publicitate\nGlovo e cel mai rapid") == ["Glovo"]
    assert _names("Publicitate | Glovo e cel mai rapid") == ["Glovo"]
    assert _names("Fără publicitate, doar Glovo") == []


def test_fold_keeps_length() -> None:
    s = "Mulțumesc ş 🔥 ẞ ﬁ İ"
    assert len(fold(s)) == len(s)
    assert len(fold(s, keep_case=True)) == len(s)
    assert fold("Mulțumesc ş") == "multumesc s"


def test_post_text() -> None:
    assert post_text(None, "Salut", ["glovo", "#ad"]) == "Salut\n#glovo #ad"
    assert post_text("Titlu", None, []) == "Titlu"


def test_several_brands_one_row_each() -> None:
    assert sorted(_names("Glovo și eMAG #ad, din nou Glovo")) == ["Glovo", "eMAG"]


def test_real_dictionary_smoke(conn: sqlite3.Connection, org: Organization) -> None:
    import_sponsors_csv(conn, org.id, (SEED_DIR / "brands.csv").read_text(encoding="utf-8"))
    brands = org_brands(conn, org.id, load_brand_terms())
    found = detect_post("Mulțumim eMAG! #publicitate", False, brands, load_disclosure_terms())
    assert [(d.brand, d.category) for d in found] == [("eMAG", "ecommerce")]


def test_decomposed_diacritics_still_match() -> None:  # S3
    import unicodedata

    text = unicodedata.normalize("NFD", "colaborare plătită cu Orange")
    assert text != unicodedata.normalize("NFC", text)
    assert _names(text) == ["Orange"]


# --- Layer 3, visual ---------------------------------------------------------------------

FRAMES = [f"media/sheets/tiktok-v1/frame_{i}.jpg" for i in range(9)]
TIMES = frame_times(90)


def seeded_brands(conn: sqlite3.Connection, org_id: int) -> list[Brand]:
    import_sponsors_csv(conn, org_id, (SEED_DIR / "brands.csv").read_text(encoding="utf-8"))
    return org_brands(conn, org_id, load_brand_terms())


def seen(
    brand: str,
    tile: int = 4,
    kind: DetectionKind = "logo",
    confidence: float = 0.9,
    risk: RiskCategory | None = None,
) -> VisualFinding:
    return VisualFinding(
        brand=brand,
        tile_index=tile,
        kind=kind,
        description=f"{brand or 'risk'} on screen",
        confidence=confidence,
        risk_category=risk,
    )


def visual(
    findings: list[VisualFinding],
    brands: list[Brand],
    paid_brands: Collection[str] = (),
    overrides: Sequence[VisualOverride] = (),
) -> VisualResult:
    return visual_exposures(
        findings,
        brands,
        TIMES,
        FRAMES,
        external_id="v1",
        paid_brands=paid_brands,
        overrides=overrides,
    )


def test_visual_logo_is_organic_with_frame_and_timestamp(
    conn: sqlite3.Connection, org: Organization
) -> None:
    result = visual([seen("Coca-Cola")], seeded_brands(conn, org.id))
    (row,) = result.exposures
    assert row.brand == "Coca-Cola"
    assert row.exposure_type == "organic_visual"
    assert row.category == "soft_drinks"
    assert row.tile_index == 4
    assert row.timestamp_sec == 45
    assert row.frame_path == FRAMES[4]
    assert row.confidence == 0.9
    assert row.matched_text == "Coca-Cola on screen [logo, tile 4, 0:45]"
    assert result.unknown == []


def test_visual_never_paid_ad(conn: sqlite3.Connection, org: Organization) -> None:
    kinds: list[DetectionKind] = ["logo", "product", "text", "risk"]
    findings = [seen("Pepsi", tile=i, kind=k) for i, k in enumerate(kinds)]
    findings += [seen("", kind="risk", risk="alcohol"), seen("Ursus", kind="risk")]
    result = visual(findings, seeded_brands(conn, org.id))
    assert result.exposures
    assert {e.exposure_type for e in result.exposures} <= {"organic_visual", "safety_risk"}


def test_visual_unknown_brand_reported_not_stored(
    conn: sqlite3.Connection, org: Organization
) -> None:
    result = visual([seen("Zorbex"), seen("Zorbex", tile=2)], seeded_brands(conn, org.id))
    assert result.exposures == []
    assert result.unknown == ["Zorbex"]


def test_visual_low_confidence_dropped(conn: sqlite3.Connection, org: Organization) -> None:
    brands = seeded_brands(conn, org.id)
    assert visual([seen("Coca-Cola", confidence=0.49)], brands).exposures == []
    assert len(visual([seen("Coca-Cola", confidence=0.5)], brands).exposures) == 1


def test_visual_risk_without_brand_uses_category(
    conn: sqlite3.Connection, org: Organization
) -> None:
    result = visual([seen("", kind="risk", risk="alcohol")], seeded_brands(conn, org.id))
    (row,) = result.exposures
    assert (row.brand, row.category, row.exposure_type) == ("Alcohol", "alcohol", "safety_risk")
    other = visual([seen("", kind="risk")], seeded_brands(conn, org.id)).exposures[0]
    assert (other.brand, other.category) == ("Other", "other")


def test_visual_risk_with_catalog_brand_keeps_its_risk_category(  # I1
    conn: sqlite3.Connection, org: Organization
) -> None:
    brands = seeded_brands(conn, org.id)
    (row,) = visual([seen("Ursus", kind="risk", risk="alcohol")], brands).exposures
    assert (row.brand, row.category, row.exposure_type) == ("Ursus", "alcohol", "safety_risk")
    (lidl,) = visual([seen("Lidl", kind="risk", risk="alcohol")], brands).exposures
    assert (lidl.brand, lidl.category) == ("Lidl", "alcohol")
    assert matching_exclusion(lidl.category, ["alcohol"]) == "alcohol"
    (no_risk,) = visual([seen("Ursus", kind="risk")], brands).exposures
    assert no_risk.category == "beer"


def test_visual_one_row_per_brand_best_tile(conn: sqlite3.Connection, org: Organization) -> None:
    brands = seeded_brands(conn, org.id)
    result = visual([seen("Pepsi", tile=2, confidence=0.7), seen("Pepsi", tile=6)], brands)
    (row,) = result.exposures
    assert row.tile_index == 6
    tie = visual([seen("Pepsi", tile=5), seen("Pepsi", tile=1)], brands).exposures
    assert [r.tile_index for r in tie] == [1]


def test_visual_risk_and_sighting_of_one_brand_both_kept(  # S1
    conn: sqlite3.Connection, org: Organization
) -> None:
    brands = seeded_brands(conn, org.id)
    findings = [
        seen("Ursus", confidence=0.95),
        seen("Ursus", kind="risk", risk="alcohol", tile=7),
    ]
    sighting, risk = visual(findings, brands).exposures
    assert (sighting.brand, sighting.exposure_type, sighting.tile_index) == (
        "Ursus",
        "organic_visual",
        4,
    )
    assert (risk.brand, risk.category, risk.exposure_type) == ("Alcohol", "alcohol", "safety_risk")
    assert risk.tile_index == 7 and risk.matched_text.startswith("Ursus: ")
    assert fold(sighting.brand) != fold(risk.brand)  # distinct unique-index keys


def test_visual_skips_brand_already_paid(conn: sqlite3.Connection, org: Organization) -> None:
    brands = seeded_brands(conn, org.id)
    result = visual([seen("Coca-Cola"), seen("Pepsi")], brands, paid_brands={"Coca-Cola"})
    assert [r.brand for r in result.exposures] == ["Pepsi"]


def test_visual_overrides_drop_and_rename(conn: sqlite3.Connection, org: Organization) -> None:
    brands = seeded_brands(conn, org.id)
    overrides = [
        VisualOverride("v1", "Pepsi", "drop", ""),
        VisualOverride("v1", "coca cola", "rename", "Ursus"),
        VisualOverride("other", "Lidl", "drop", ""),
    ]
    findings = [seen("PEPSI"), seen("Coca Cola", tile=3), seen("Lidl", tile=5)]
    result = visual(findings, brands, overrides=overrides)
    assert sorted(r.brand for r in result.exposures) == ["Lidl", "Ursus"]


def test_load_visual_overrides(tmp_path: Path) -> None:
    path = tmp_path / "o.csv"
    path.write_text(
        "external_id,brand,action,new_brand,notes\n"
        "123,Pepsi,drop,,a can of something else\n"
        "124,Coca Cola,rename,Pepsi,\n",
        encoding="utf-8",
    )
    assert load_visual_overrides(path) == [
        VisualOverride("123", "Pepsi", "drop", ""),
        VisualOverride("124", "Coca Cola", "rename", "Pepsi"),
    ]
    path.write_text("external_id,brand,action,new_brand,notes\n1,X,keep,,\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_visual_overrides(path)
    assert load_visual_overrides() == []


def test_resolve_brand_variant_and_hit(conn: sqlite3.Connection, org: Organization) -> None:
    brands = seeded_brands(conn, org.id)
    hit = resolve_brand("coca cola zero", brands)
    assert hit is not None and hit.name == "Coca-Cola"
    exact = resolve_brand("PEPSI", brands)
    assert exact is not None and exact.name == "Pepsi"
    assert resolve_brand("Coca-Cola vs Pepsi", brands) is None
    assert resolve_brand("Zorbex", brands) is None
    assert resolve_brand("", brands) is None


def test_visual_finding_rejects_tile_9_and_confidence_above_1() -> None:
    base = {"brand": "Pepsi", "kind": "logo", "description": "can"}
    with pytest.raises(ValidationError):
        VisualFinding.model_validate({**base, "tile_index": 9, "confidence": 0.9})
    with pytest.raises(ValidationError):
        VisualFinding.model_validate({**base, "tile_index": 0, "confidence": 1.4})
    VisualFindings.model_validate({"items": [{**base, "tile_index": 8, "confidence": 1}]})


def test_prompt_loads() -> None:
    text = load_prompt("contact_sheet_vision")
    assert "tile" in text


def _brands_hit(
    conn: sqlite3.Connection, org: Organization, text: str, sponsored: bool
) -> list[str]:
    brands = seeded_brands(conn, org.id)
    return [d.brand for d in detect_post(text, sponsored, brands, load_disclosure_terms())]


def test_big_mac_is_not_mac_cosmetics(conn: sqlite3.Connection, org: Organization) -> None:  # I4
    for text in ("Noul BIG MAC la McDonald's #ad", "Big Mac la McDonald's #ad", "Un MAC #ad"):
        assert "MAC Cosmetics" not in _brands_hit(conn, org, text, True), text
    assert _brands_hit(conn, org, "Noul BIG MAC la McDonald's #ad", True) == ["McDonald's"]


def test_mac_cosmetics_still_found_by_name_and_handle(
    conn: sqlite3.Connection, org: Organization
) -> None:
    assert _brands_hit(conn, org, "Machiaj cu MAC Cosmetics #ad", False) == ["MAC Cosmetics"]
    assert _brands_hit(conn, org, "Machiaj @maccosmetics #ad", False) == ["MAC Cosmetics"]


def test_unknown_brand_is_the_tagged_account() -> None:  # I1
    terms = load_disclosure_terms()
    found = detect_unknown_brand("Salut\nCo-authors: @somebrandro", True, terms, "instagram")
    assert found is not None
    assert (found.brand, found.category) == ("somebrandro", "uncategorized")
    assert found.confidence == 0.95
    mention = detect_unknown_brand("Cu @altbrand #ad", False, terms, "instagram")
    assert mention is not None and mention.brand == "altbrand"
    # the creator's own handle is not the partner
    own = detect_unknown_brand("Cu @selly si @altbrand #ad", False, terms, "instagram", "@Selly")
    assert own is not None and own.brand == "altbrand"


def test_unknown_brand_needs_a_paid_signal_and_a_tag() -> None:
    terms = load_disclosure_terms()
    assert detect_unknown_brand("Cu @altbrand", False, terms, "instagram") is None
    assert detect_unknown_brand("Cu mine #ad", False, terms, "instagram") is None
    assert detect_unknown_brand("Cu @altbrand #ad", True, terms, "tiktok") is None


def test_shown_visual_applies_overrides_and_the_confidence_floor() -> None:
    findings = [
        seen("Coca-Cola", confidence=0.9),
        seen("Pepsi", confidence=0.4),
        seen("Fanta", confidence=0.8),
        seen("Sprite", confidence=0.7),
    ]
    overrides = [
        VisualOverride("v1", "Fanta", "drop", ""),
        VisualOverride("v1", "Sprite", "rename", "7Up"),
        VisualOverride("other", "Coca-Cola", "drop", ""),
    ]
    shown = shown_visual(findings, "v1", overrides)
    assert [f.brand for f in shown] == ["Coca-Cola", "7Up"]
