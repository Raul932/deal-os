import sqlite3

from app.config import SEED_DIR
from app.models.schemas import Organization
from app.services.detection import (
    PLATFORM_SIGNAL,
    PLATFORM_SIGNALS,
    Brand,
    BrandTerm,
    Detection,
    DisclosureTerm,
    MatchMode,
    detect_post,
    find_disclosures,
    fold,
    load_brand_terms,
    load_disclosure_terms,
    org_brands,
    post_text,
)
from app.services.orgs import import_sponsors_csv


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
