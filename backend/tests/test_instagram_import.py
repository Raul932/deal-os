import json
import shutil
from pathlib import Path
from typing import Any, cast

import pytest

from app.services.cache import JsonValue
from app.services.instagram_import import import_path, latest_posts, parse_items

FIXTURE = Path(__file__).parent / "fixtures" / "instagram" / "profile.json"


def _items() -> list[JsonValue]:
    return cast(list[JsonValue], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _by_code() -> dict[str, Any]:
    return {p.external_id: p for p in parse_items(_items())}


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def test_parse_newest_first() -> None:
    posts = parse_items(_items())
    dates = [p.posted_at or "" for p in posts]
    assert dates == sorted(dates, reverse=True)
    assert posts[0].external_id == "Dg0QcAfgUdw"
    # The pinned 2024 post is last, and drops out under a limit.
    assert posts[-1].external_id == "C4QnliMqOgI"
    assert "C4QnliMqOgI" not in {p.external_id for p in parse_items(_items(), limit=5)}


def test_item_without_shortcode_skipped() -> None:
    posts = parse_items([*_items(), "not an object", {"url": "https://x"}])
    assert len(posts) == 6


def test_maps_fields() -> None:
    post = _by_code()["Dg0QcAfgUdw"]
    assert post.platform == "instagram"
    assert post.url == "https://www.instagram.com/p/Dg0QcAfgUdw/"
    assert post.posted_at == "2026-12-11T17:27:26.000Z"
    assert post.views == 149063
    assert post.comments_count == 105
    assert post.cover_image_url is None
    assert post.is_sponsored is False


def test_photo_views_null() -> None:
    by_code = _by_code()
    assert by_code["DfhNVl_I8ZL"].views is None  # Image
    assert by_code["DgvFLXdAJI5"].views is None  # Sidecar


def test_paid_label_sets_sponsored() -> None:
    by_code = _by_code()
    assert by_code["Dd59LyHgtjO"].is_sponsored is True
    label_only = {"shortCode": "A1", "url": "https://www.instagram.com/p/A1/"}
    [labelled] = parse_items([{**label_only, "paidPartnershipLabel": True}])
    [flagged] = parse_items([{**label_only, "isSponsored": True}])
    assert labelled.is_sponsored and flagged.is_sponsored


def test_coauthor_line_added() -> None:
    caption = _by_code()["Dd59LyHgtjO"].caption or ""
    assert caption.splitlines()[-1] == "Co-authors: @pepsiromania"


def test_coauthor_line_not_duplicated() -> None:
    by_code = _by_code()
    assert "Co-authors:" not in (by_code["DdT8kLBgIpG"].caption or "")  # caption has @pepsiromania
    # The owner listed as co-author of her own post is not a co-author line either.
    assert "Co-authors:" not in (by_code["DfhNVl_I8ZL"].caption or "")


def test_import_path_normalizes_handle() -> None:
    assert import_path("@AlinaEremia").name == "alinaeremia.json"
    assert import_path("majii.ro").name == "majii.ro.json"


def test_latest_posts_reads_file() -> None:
    assert latest_posts("@nobody") == []
    path = import_path("@AlinaEremia")
    path.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, path)
    assert len(latest_posts("@AlinaEremia")) == 6


def test_malformed_file_is_skipped_with_a_reason() -> None:  # S4
    path = import_path("@trunc")
    path.parent.mkdir(parents=True)
    path.write_text('[{"shortCode": "A1", "url"', encoding="utf-8")
    warnings: list[str] = []
    assert latest_posts("@trunc", warnings) == []
    assert len(warnings) == 1 and "trunc.json" in warnings[0] and "JSON" in warnings[0]


def test_non_utf8_file_is_skipped() -> None:  # S4
    path = import_path("@latin")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"[\xe9]")
    warnings: list[str] = []
    assert latest_posts("@latin", warnings) == []
    assert "UTF-8" in warnings[0]


def test_oversized_file_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:  # S4
    monkeypatch.setattr("app.services.import_files.MAX_IMPORT_BYTES", 10)
    path = import_path("@big")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_items()), encoding="utf-8")
    warnings: list[str] = []
    assert latest_posts("@big", warnings) == []
    assert "over" in warnings[0]


def test_handle_with_path_parts_reads_nothing(tmp_path: Path) -> None:  # S5
    (tmp_path / "imports").mkdir()
    (tmp_path / "imports" / "x.json").write_text(json.dumps(_items()), encoding="utf-8")
    warnings: list[str] = []
    assert latest_posts("../../x", warnings) == []
    assert latest_posts("a/b", warnings) == []
    assert len(warnings) == 2


def test_short_code_with_path_parts_is_skipped() -> None:  # S5
    bad: dict[str, JsonValue] = {
        "shortCode": "../../../secret",
        "url": "https://www.instagram.com/p/x/",
    }
    ok: dict[str, JsonValue] = {"shortCode": "_Ab-1", "url": "https://www.instagram.com/p/_Ab-1/"}
    assert [p.external_id for p in parse_items([bad, ok])] == ["_Ab-1"]


def test_ad_decision_and_brand_kept() -> None:  # #114
    item: dict[str, JsonValue] = {
        "shortCode": "Dg1",
        "url": "https://www.instagram.com/p/Dg1/",
        "timestamp": "2026-12-10T10:00:00.000Z",
        "ownerUsername": "legacy_med_aviatorilor",
        "coauthors": ["biancadragusanu18"],
        "caption": "Programari pe WhatsApp",
        "adDecision": "suspected",
        "adReason": "Clinic owns the collab post",
    }
    [post] = parse_items([item], owner="biancadragusanu18")
    assert (post.ad_decision, post.ad_reason, post.ad_brand) == (
        "suspected",
        "Clinic owns the collab post",
        "legacy_med_aviatorilor",
    )
    [plain] = parse_items([{**item, "adDecision": None}])
    assert plain.ad_decision is None


def _reel(**counts: int | None) -> dict[str, JsonValue]:
    item: dict[str, JsonValue] = {
        "shortCode": "Reel1",
        "url": "https://www.instagram.com/reel/Reel1/",
        "timestamp": "2026-12-10T10:00:00.000Z",
    }
    item.update(counts)
    return item


def test_reel_plays_used_when_no_view_count() -> None:  # #158
    [post] = parse_items([_reel(videoViewCount=None, videoPlayCount=12000)])
    assert post.views == 12000


def test_view_count_wins_over_plays() -> None:  # #158
    [post] = parse_items([_reel(videoViewCount=9000, videoPlayCount=12000)])
    assert post.views == 9000
