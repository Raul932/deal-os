from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.config import FutureStarsProfileCheck, load_pricing
from app.services.prospect_checks import CheckFacts, CheckPost, judge

CHECKED_AT = datetime(2026, 12, 13, 9, 30, tzinfo=UTC)
CFG = FutureStarsProfileCheck(
    queue_size=10,
    followers_tolerance=0.25,
    min_posts_30d=3,
    posts_window_days=30,
    min_views_ratio=0.05,
)


def post(days_ago: int | None = 1, views: int | None = 4000, n: int = 0) -> CheckPost:
    posted = None if days_ago is None else CHECKED_AT.date() - timedelta(days=days_ago)
    return CheckPost(
        url=f"https://www.tiktok.com/@ana/video/{n}", posted_at=posted, views=views, paid_label=None
    )


def facts(**over: Any) -> CheckFacts:
    clean = CheckFacts(
        checked_at=CHECKED_AT,
        found=True,
        private=False,
        followers=40000,
        account_kind="person",
        account_kind_reason="Talks to the camera in her own videos.",
        romanian=True,
        romanian_reason="Speaks Romanian in the videos.",
        posts=tuple(post(days_ago=i + 1, n=i) for i in range(12)),
        screenshot_url=None,
    )
    return replace(clean, **over)


def one_reason_with(reasons: list[str], *parts: str) -> bool:
    return any(all(p in r for p in parts) for r in reasons)


def test_profile_check_config_parses() -> None:
    check = load_pricing().future_stars.profile_check
    assert check == CFG


def test_clean_case_confirmed() -> None:
    result = judge(facts(), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.reasons == []
    assert result.followers_seen == 40000
    assert result.posts_30d == 12
    assert result.median_views == 4000
    assert result.views_ratio == pytest.approx(0.1)
    assert result.checked_at == CHECKED_AT
    assert result.account_kind == "person"


def test_not_found_rejected() -> None:
    result = judge(facts(found=False, followers=None, posts=()), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "not found")


def test_private_rejected() -> None:
    result = judge(facts(private=True), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "private")


@pytest.mark.parametrize("kind", ["brand", "fan_page", "repost_page"])
def test_brand_fan_repost_rejected(kind: str) -> None:
    result = judge(facts(account_kind=kind), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, kind.replace("_", " "))


def test_not_romanian_rejected() -> None:
    result = judge(facts(romanian=False), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "Romanian")


def test_unclear_kind_doubtful() -> None:
    result = judge(facts(account_kind="unclear"), 40000, CFG)
    assert result.verdict == "doubtful"
    assert one_reason_with(result.reasons, "unclear")


def test_null_kind_doubtful() -> None:
    result = judge(facts(account_kind=None), 40000, CFG)
    assert result.verdict == "doubtful"
    assert one_reason_with(result.reasons, "unclear")


def test_saw_too_little_doubtful() -> None:
    result = judge(facts(romanian=None, posts=()), 40000, CFG)
    assert result.verdict == "doubtful"
    assert "The check saw too little: probably a login wall" in result.reasons


def test_followers_off_by_more_than_25pct_doubtful() -> None:
    off = judge(facts(followers=30000), 41000, CFG)
    assert off.verdict == "doubtful"
    assert one_reason_with(off.reasons, "30,000", "41,000", "27%")
    near = judge(facts(followers=31000), 40000, CFG)
    assert near.verdict == "confirmed"


def test_few_recent_posts_doubtful() -> None:
    posts = (post(1, n=0), post(5, n=1)) + tuple(post(40 + i, n=2 + i) for i in range(10))
    result = judge(facts(posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.posts_30d == 2
    assert "12 posts seen, 2 in the last 30 days (needs 3)" in result.reasons


def test_low_views_ratio_doubtful() -> None:
    posts = tuple(post(i + 1, views=1500, n=i) for i in range(12))
    result = judge(facts(posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.median_views == 1500
    assert result.views_ratio == 0.0375
    assert one_reason_with(result.reasons, "1,500", "40,000", "3.8%", "5%")


def test_nulls_skip_rules() -> None:
    no_stored = judge(facts(followers=10000), None, CFG)
    assert no_stored.verdict == "confirmed"

    undated = tuple(post(None, n=i) for i in range(12))
    result = judge(facts(posts=undated), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.posts_30d is None

    no_views = tuple(post(i + 1, views=None, n=i) for i in range(12))
    result = judge(facts(posts=no_views), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.median_views is None
    assert result.views_ratio is None


def test_ratio_uses_stored_when_seen_is_null() -> None:
    posts = tuple(post(i + 1, views=1500, n=i) for i in range(12))
    result = judge(facts(followers=None, posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.views_ratio == 0.0375
    assert result.followers_seen is None


def test_no_follower_count_skips_ratio() -> None:
    result = judge(facts(followers=None), None, CFG)
    assert result.verdict == "confirmed"
    assert result.views_ratio is None
    assert result.median_views == 4000


def test_rejected_wins_over_doubtful() -> None:
    posts = (post(1, n=0),) + tuple(post(40 + i, n=1 + i) for i in range(11))
    result = judge(facts(private=True, posts=posts), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "private")
    assert "12 posts seen, 1 in the last 30 days (needs 3)" in result.reasons


def test_window_counts_from_checked_at() -> None:
    edge = (post(30, n=0), post(1, n=1), post(2, n=2))
    assert judge(facts(posts=edge), 40000, CFG).posts_30d == 3
    outside = (post(31, n=0), post(1, n=1), post(2, n=2))
    result = judge(facts(posts=outside), 40000, CFG)
    assert result.posts_30d == 2
    assert result.verdict == "doubtful"


def test_reasons_carry_fields_through() -> None:
    result = judge(facts(screenshot_url="/media/prospect_checks/tiktok-ana.png"), 40000, CFG)
    assert result.screenshot_url == "/media/prospect_checks/tiktok-ana.png"
    assert result.account_kind_reason == "Talks to the camera in her own videos."
    assert result.romanian_reason == "Speaks Romanian in the videos."
