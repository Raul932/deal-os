"""The funnel role table (#131, Part G): G2's unit test."""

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
