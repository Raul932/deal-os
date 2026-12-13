"""The funnel role table (#131, Part G): G2's unit test."""

import json
import sqlite3
from pathlib import Path
from typing import get_args

import pytest
import yaml
from pydantic import ValidationError

from app.config import Platform
from app.models.schemas import IntegrationLevel, InternalKind, Organization
from app.services.funnel import (
    FUNNEL_PATH,
    asset_role,
    creator_role,
    load_funnel,
    read_funnel,
    slot_role,
)
from app.services.platforms import main_platform
from tests.test_platforms import _posts, _with_handles  # pyright: ignore[reportPrivateUsage]


def test_the_table_is_the_starting_one() -> None:
    cfg = load_funnel()
    assert cfg.creators == {
        "youtube": "consideration",
        "tiktok": "awareness",
        "instagram": "awareness",
    }
    assert cfg.slots == {"subtle": "awareness", "prop": "consideration", "hero": "conversion"}
    assert cfg.assets == {
        "owned_event": "awareness",
        "music_sync": "awareness",
        "cameo": "awareness",
    }


def test_every_platform_level_and_kind_gives_its_configured_role() -> None:
    raw = yaml.safe_load(FUNNEL_PATH.read_text(encoding="utf-8"))
    for platform in get_args(Platform):
        assert creator_role(platform) == raw["creators"][platform], platform
    for level in get_args(IntegrationLevel):
        assert slot_role(level) == raw["slots"][level], level
    for kind in get_args(InternalKind):
        assert asset_role(kind) == raw["assets"][kind], kind


def test_no_platform_or_level_gives_no_role() -> None:
    assert creator_role(None) is None
    assert slot_role(None) is None
    assert creator_role("myspace") is None


def test_a_creator_on_two_platforms_takes_the_role_of_most_of_its_last_ten(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _with_handles(conn, org, "Mixed", youtube_handle="@mixed", tiktok_handle="@mixed")
    _posts(conn, cid, "tiktok", [11, 12, 13, 14, 15, 16])
    _posts(conn, cid, "youtube", [17, 18, 19, 20])
    _posts(conn, cid, "youtube", [1, 2, 3, 4, 5, 6, 7, 8])  # older than the newest 10
    assert main_platform(conn, cid) == "tiktok"
    assert creator_role(main_platform(conn, cid)) == "awareness"
    # Five more YouTube posts, newer: YouTube now holds most of the last 10.
    _posts(conn, cid, "youtube", [21, 22, 23, 24, 25])
    assert creator_role(main_platform(conn, cid)) == "consideration"


def test_an_unknown_key_or_stage_is_refused(tmp_path: Path) -> None:
    bad_key = tmp_path / "bad_key.yaml"
    bad_key.write_text(
        "creators: {youtube: consideration, myspace: awareness}\nslots: {}\nassets: {}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="myspace"):
        read_funnel(bad_key)
    bad_stage = tmp_path / "bad_stage.yaml"
    bad_stage.write_text("creators: {youtube: loyalty}\nslots: {}\nassets: {}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        read_funnel(bad_stage)


_FULL = {
    "creators": {"youtube": "consideration", "tiktok": "awareness", "instagram": "awareness"},
    "slots": {"subtle": "awareness", "prop": "consideration", "hero": "conversion"},
    "assets": {"owned_event": "awareness", "music_sync": "awareness", "cameo": "awareness"},
}


def test_a_missing_key_is_refused(tmp_path: Path) -> None:
    table = {**_FULL, "slots": {"subtle": "awareness", "prop": "consideration"}}
    path = tmp_path / "missing.yaml"
    path.write_text(json.dumps(table), encoding="utf-8")
    with pytest.raises(ValidationError, match="hero"):
        read_funnel(path)


def test_an_empty_table_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text(json.dumps({**_FULL, "assets": {}}), encoding="utf-8")
    with pytest.raises(ValidationError, match="assets is missing keys"):
        read_funnel(path)


def test_the_full_table_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "full.yaml"
    path.write_text(json.dumps(_FULL), encoding="utf-8")
    assert read_funnel(path).slots["hero"] == "conversion"


def test_startup_loads_the_funnel_table() -> None:
    import inspect

    from app import main

    assert "load_funnel()" in inspect.getsource(main.lifespan)


def test_no_posts_and_two_handles_gives_no_guessed_platform(
    conn: sqlite3.Connection, org: Organization
) -> None:
    both = _with_handles(conn, org, "Both", youtube_handle="@b", tiktok_handle="@b")
    assert main_platform(conn, both, single_handle_only=True) is None
    one = _with_handles(conn, org, "One", tiktok_handle="@one")
    assert main_platform(conn, one, single_handle_only=True) == "tiktok"
    _posts(conn, both, "tiktok", [1, 2])
    assert main_platform(conn, both, single_handle_only=True) == "tiktok"
