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
