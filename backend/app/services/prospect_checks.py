"""Future Stars profile checks (#168): the verdict on what a Chrome session saw.

The session only reads the page. Every number and the verdict come from `judge`, with the
thresholds in `future_stars.profile_check` in pricing.yaml. A null value is unknown: it skips
its own rule and never counts as 0.
"""

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.config import FutureStarsProfileCheck
from app.models.schemas import AccountKind, ProfileCheck, Verdict

REJECTED_KINDS: dict[AccountKind, str] = {
    "brand": "a brand",
    "fan_page": "a fan page",
    "repost_page": "a repost page",
}
SAW_TOO_LITTLE = "The check saw too little: probably a login wall"


@dataclass(frozen=True)
class CheckPost:
    url: str
    posted_at: date | None
    views: int | None
    paid_label: bool | None  # not part of the verdict


@dataclass(frozen=True)
class CheckFacts:
    """One check file, as read. `posts` holds the newest posts the session saw."""

    checked_at: datetime
    found: bool
    private: bool
    followers: int | None
    account_kind: AccountKind | None
    account_kind_reason: str | None
    romanian: bool | None
    romanian_reason: str | None
    posts: tuple[CheckPost, ...]
    screenshot_url: str | None


def _rejections(facts: CheckFacts) -> list[str]:
    if not facts.found:
        return ["Profile not found"]
    reasons: list[str] = []
    if facts.private:
        reasons.append("The account is private")
    if facts.account_kind in REJECTED_KINDS:
        reasons.append(f"The account is {REJECTED_KINDS[facts.account_kind]}, not a person")
    if facts.romanian is False:
        reasons.append("Not a Romanian creator")
    return reasons


def _posts_30d(facts: CheckFacts, cfg: FutureStarsProfileCheck) -> int | None:
    """Dated posts from the window start (the check's date minus the window) on. None when
    no post has a date."""
    dated = [p.posted_at for p in facts.posts if p.posted_at is not None]
    if not dated:
        return None
    start = facts.checked_at.date() - timedelta(days=cfg.posts_window_days)
    return sum(1 for d in dated if d >= start)


def _median_views(facts: CheckFacts) -> int | None:
    views = [p.views for p in facts.posts if p.views is not None]
    return round(statistics.median(views)) if views else None


def judge(
    facts: CheckFacts, stored_followers: int | None, cfg: FutureStarsProfileCheck
) -> ProfileCheck:
    """The verdict on one check: Rejected rules first, then Doubtful; the worst that fired
    wins. Each rule that fires adds one reason with its numbers."""
    reasons = _rejections(facts)
    verdict: Verdict = "rejected" if reasons else "confirmed"
    posts_30d = _posts_30d(facts, cfg)
    median_views = _median_views(facts)
    base = facts.followers if facts.followers is not None else stored_followers
    views_ratio = round(median_views / base, 4) if median_views is not None and base else None

    if facts.found:
        doubts: list[str] = []
        if facts.account_kind is None or facts.account_kind == "unclear":
            doubts.append("Account kind unclear: not sure it is a person")
        if facts.romanian is None and not facts.posts:
            doubts.append(SAW_TOO_LITTLE)
        if facts.followers is not None and stored_followers:
            gap = abs(facts.followers - stored_followers) / stored_followers
            if gap > cfg.followers_tolerance:
                doubts.append(
                    f"{facts.followers:,} followers seen, {stored_followers:,} stored: "
                    f"{gap:.0%} apart (more than {cfg.followers_tolerance:.0%})"
                )
        if posts_30d is not None and posts_30d < cfg.min_posts_30d:
            doubts.append(
                f"{len(facts.posts)} posts seen, {posts_30d} in the last "
                f"{cfg.posts_window_days} days (needs {cfg.min_posts_30d})"
            )
        if median_views is not None and base:
            if median_views / base < cfg.min_views_ratio:
                doubts.append(
                    f"Median views {median_views:,} on {base:,} followers: "
                    f"{views_ratio:.1%} (needs {cfg.min_views_ratio:.0%})"
                )
        if doubts and verdict == "confirmed":
            verdict = "doubtful"
        reasons += doubts

    return ProfileCheck(
        verdict=verdict,
        checked_at=facts.checked_at,
        followers_seen=facts.followers,
        posts_30d=posts_30d,
        median_views=median_views,
        views_ratio=views_ratio,
        reasons=reasons,
        account_kind=facts.account_kind,
        account_kind_reason=facts.account_kind_reason,
        romanian_reason=facts.romanian_reason,
        screenshot_url=facts.screenshot_url,
    )
