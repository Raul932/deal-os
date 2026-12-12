"""The Chrome session's ad call on each exported item, and the brand a lead is for (#114)."""

from app.services.ad_decision import ad_fields, post_brand, story_brand
from app.services.cache import JsonValue


def test_story_brand_prefers_partner_then_first_mention() -> None:
    assert story_brand({"partnerBrand": "@LidlRomania", "mentions": ["x"]}) == "lidlromania"
    assert story_brand({"partnerBrand": None, "mentions": ["tasihomestudio", "b"]}) == (
        "tasihomestudio"
    )
    assert story_brand({"mentions": []}) is None


def test_post_brand_order() -> None:
    coauthor: dict[str, JsonValue] = {
        "ownerUsername": "biancadragusanu18",
        "coauthors": ["biancadragusanu18", "legacy_med_aviatorilor"],
        "caption": "@other",
    }
    assert post_brand(coauthor, "biancadragusanu18") == "legacy_med_aviatorilor"
    collab: dict[str, JsonValue] = {
        "ownerUsername": "Legacy_Med_Aviatorilor",
        "coauthors": [],
        "caption": "@other",
    }
    assert post_brand(collab, "biancadragusanu18") == "legacy_med_aviatorilor"
    caption: dict[str, JsonValue] = {
        "ownerUsername": "biancadragusanu18",
        "caption": "Hi @BiancaDragusanu18 @pinkobucharest.",
    }
    assert post_brand(caption, "biancadragusanu18") == "pinkobucharest"
    untagged: dict[str, JsonValue] = {"ownerUsername": "biancadragusanu18", "caption": "no tags"}
    assert post_brand(untagged, "biancadragusanu18") is None


def test_post_brand_without_owner_skips_owner_rule() -> None:
    item: dict[str, JsonValue] = {"ownerUsername": "someone", "caption": "@brand"}
    assert post_brand(item, None) == "brand"


def test_ad_fields() -> None:
    assert ad_fields({"adDecision": "suspected", "adReason": " tag + link "}) == (
        "suspected",
        "tag + link",
    )
    assert ad_fields({"adDecision": "maybe", "adReason": "x"}) == (None, "x")
    assert ad_fields({}) == (None, None)


def test_story_brand_skips_the_creators_own_handle() -> None:  # review S3
    item: dict[str, JsonValue] = {"mentions": ["@Self", "somebrand"]}
    assert story_brand(item, "self") == "somebrand"
    assert story_brand({"partnerBrand": "@self", "mentions": []}, "self") is None
    assert story_brand({"mentions": ["self"]}, "@self") is None


def test_story_brand_ignores_email_addresses() -> None:  # review S3
    assert story_brand({"mentions": ["collab@gmail.com"]}) is None
    assert story_brand({"mentions": ["collab@gmail.com", "brand"]}) == "brand"


def test_post_brand_ignores_the_domain_of_an_email_address() -> None:  # review S3
    item: dict[str, JsonValue] = {"caption": "Business: collab@gmail.com"}
    assert post_brand(item, "me") is None
    item = {"caption": "collab@gmail.com cu @pinkobucharest"}
    assert post_brand(item, "me") == "pinkobucharest"
