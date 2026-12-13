import json
from pathlib import Path

import pytest

from app.config import data_dir
from app.services.cache import JsonValue
from app.services.story_import import latest_stories, story_caption

STORY: dict[str, JsonValue] = {
    "storyId": "3512345678901234567",
    "url": "https://www.instagram.com/stories/andragogan/3512345678901234567/",
    "takenAt": "2026-12-11T18:20:00+02:00",
    "capturedAt": "2026-12-12T09:05:00+02:00",
    "paidPartnershipLabel": True,
    "partnerBrand": "lidlromania",
    "visibleText": "Promo de Crăciun",
    "mentions": ["lidlromania", "andragogan_dance"],
    "isVideo": True,
}


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def write_stories(platform: str, handle: str, items: list[JsonValue]) -> None:
    path = data_dir() / "imports" / "chrome" / "stories" / platform / f"{handle}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items), encoding="utf-8")


def write_screenshot(platform: str, story_id: str) -> None:
    shot = data_dir() / "imports" / "chrome" / platform / "screens" / f"story-{story_id}.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(b"\x89PNGfake")


def test_labelled_story_becomes_sponsored_item() -> None:
    write_stories("instagram", "andragogan", [STORY])
    write_screenshot("instagram", "3512345678901234567")
    [post] = latest_stories("instagram", "@AndraGogan")
    assert post.platform == "instagram"
    assert post.external_id == "story-3512345678901234567"
    assert post.url == STORY["url"]
    assert post.is_story is True
    assert post.is_sponsored is True
    assert post.views is None
    assert post.posted_at == "2026-12-11T18:20:00+02:00"
    assert post.captured_at == "2026-12-12T09:05:00+02:00"  # #164


def test_caption_starts_with_partner_tag() -> None:
    assert story_caption(STORY) == (
        "@lidlromania\nPaid partnership with lidlromania\nPromo de Crăciun\n@andragogan_dance"
    )


def test_caption_without_label_has_no_partner_line() -> None:
    item = {**STORY, "paidPartnershipLabel": False, "partnerBrand": None}
    assert story_caption(item) == "Promo de Crăciun\n@lidlromania\n@andragogan_dance"


def test_story_without_screenshot_is_skipped() -> None:
    write_stories("instagram", "andragogan", [STORY])
    warnings: list[str] = []
    assert latest_stories("instagram", "andragogan", warnings) == []
    assert len(warnings) == 1
    assert "3512345678901234567" in warnings[0]


def test_unsafe_story_id_is_skipped() -> None:
    write_stories("instagram", "andragogan", [{**STORY, "storyId": "../x"}])
    assert latest_stories("instagram", "andragogan", []) == []


def test_no_file_means_no_stories() -> None:
    warnings: list[str] = []
    assert latest_stories("tiktok", "andragogan", warnings) == []
    assert warnings == []


def test_tiktok_story() -> None:
    write_stories("tiktok", "andragogan", [STORY])
    write_screenshot("tiktok", "3512345678901234567")
    [post] = latest_stories("tiktok", "andragogan")
    assert (post.platform, post.is_story) == ("tiktok", True)


def test_suspected_story_keeps_ad_fields() -> None:  # #114
    story: dict[str, JsonValue] = {
        **STORY,
        "paidPartnershipLabel": False,
        "partnerBrand": None,
        "mentions": ["tasihomestudio"],
        "adDecision": "suspected",
        "adReason": "Link sticker, brand tagged",
    }
    write_stories("instagram", "alinaceusan", [story])
    write_screenshot("instagram", "3512345678901234567")
    [post] = latest_stories("instagram", "alinaceusan")
    assert (post.ad_decision, post.ad_reason, post.ad_brand) == (
        "suspected",
        "Link sticker, brand tagged",
        "tasihomestudio",
    )


@pytest.mark.parametrize(
    ("captured", "expected"),
    [
        ("2026-12-13T00:00:08.307Z", "2026-12-13T00:00:08.307000+00:00"),  # the real export's form
        ("2026-12-13T02:30:00+02:00", "2026-12-13T02:30:00+02:00"),
        ("2026-12-13T00:30:00", "2026-12-13T00:30:00+00:00"),  # naive is read as UTC
        ("yesterday", None),
        ("2026-W50-7", None),
        ("2026-12-13T00", None),
        ("20261213", None),
        ("20261213T003000Z", None),
        ("2026-12-13", None),
        ("1765584000", None),
        (None, None),
    ],
)
def test_story_keeps_only_a_valid_capture_time(  # #164
    captured: str | None, expected: str | None
) -> None:
    story: dict[str, JsonValue] = {k: v for k, v in STORY.items() if k != "capturedAt"}
    if captured is not None:
        story["capturedAt"] = captured
    write_stories("instagram", "andragogan", [story])
    write_screenshot("instagram", "3512345678901234567")
    [post] = latest_stories("instagram", "andragogan")
    assert post.captured_at == expected
