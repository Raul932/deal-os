"""Tracked links and promo codes (#131, Part C): pure functions."""

from app.services.tracking import promo_codes, slug, tracked_link, utm_sources, valid_landing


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


def test_a_utm_the_landing_has_is_replaced_not_repeated() -> None:  # I3
    link = tracked_link(
        "https://x.ro/p?utm_source=newsletter&a=1&utm_medium=mail#top", "Pepsi", 42, "Ioana Pop"
    )
    assert link == (
        "https://x.ro/p?a=1&utm_source=ioana-pop&utm_medium=creator&utm_campaign=pepsi-42#top"
    )


def test_creators_whose_names_share_a_slug_get_their_own_source() -> None:  # S1
    sources = utm_sources([(7, "Ana Pop"), (9, "Ana-Pop"), (4, "Bogdan"), (5, "!!!"), (6, "?")])
    assert sources == {
        7: "ana-pop-7",
        9: "ana-pop-9",
        4: "bogdan",
        5: "creator-5",
        6: "creator-6",
    }
    one, two = (tracked_link("https://x.ro/p", "Pepsi", 42, "Ana Pop", sources[i]) for i in (7, 9))
    assert one != two
    assert utm_sources([(7, "Ana Pop")]) == {7: "ana-pop"}
