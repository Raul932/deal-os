"""Tracked links and promo codes (#131, Part C): pure functions."""

from app.services.tracking import promo_codes, slug, tracked_link, valid_landing


def test_slug_folds_and_joins() -> None:
    assert slug("Ștefan Radu") == "stefan-radu"
    assert slug("  Pepsi Max!! ") == "pepsi-max"
    assert slug("Tudor Pavel (mock)") == "tudor-pavel-mock"
    assert slug("!!!") == ""


def test_link_carries_brand_deal_and_creator() -> None:
    assert tracked_link("https://www.pepsi.ro/zero", "Pepsi", 42, "Ștefan Radu") == (
        "https://www.pepsi.ro/zero?utm_source=stefan-radu&utm_medium=creator&utm_campaign=pepsi-42"
    )


def test_link_keeps_an_existing_query_and_fragment() -> None:  # Review Focus 3
    assert tracked_link("https://x.ro/p?a=1#top", "Pepsi", 42, "Ioana Pop") == (
        "https://x.ro/p?a=1&utm_source=ioana-pop&utm_medium=creator&utm_campaign=pepsi-42#top"
    )


def test_codes() -> None:
    assert promo_codes(42, [(7, "Ștefan Radu"), (8, "Ioana Pop")]) == {
        7: "STEFANRADU42",
        8: "IOANAPOP42",
    }
    assert promo_codes(42, [(3, "Adrian Elicopter de Lupta")]) == {3: "ADRIANELIC42"}


def test_codes_never_clash() -> None:  # Review Focus 4
    assert promo_codes(42, [(7, "Ștefan Radu"), (9, "Stefan Radu")]) == {
        7: "STEFANRADU42-7",
        9: "STEFANRADU42-9",
    }
    assert promo_codes(42, [(5, "!!!")]) == {5: "CREATOR42"}
    many = promo_codes(42, [(1, "Ana"), (2, "ANA"), (3, "Ána"), (4, "Bogdan")])
    assert len(set(many.values())) == 4
    assert many[4] == "BOGDAN42"


def test_only_http_landing_pages() -> None:  # Review Focus 3
    assert valid_landing("https://www.pepsi.ro/zero") and not valid_landing("javascript:alert(1)")
    assert valid_landing("http://pepsi.ro")
    for bad in ("", "pepsi.ro/zero", "ftp://pepsi.ro", "https://", "https://pepsi .ro", "/zero"):
        assert not valid_landing(bad), bad


def test_the_same_inputs_give_the_same_link_and_code() -> None:  # C1
    first = tracked_link("https://www.pepsi.ro/zero", "Pepsi", 45, "Majii")
    assert first == tracked_link("https://www.pepsi.ro/zero", "Pepsi", 45, "Majii")
    assert promo_codes(45, [(1, "Majii")]) == promo_codes(45, [(1, "Majii")]) == {1: "MAJII45"}
    assert tracked_link("https://www.pepsi.ro/zero", "Pepsi", 46, "Majii") != first
