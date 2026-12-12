"""Future Stars (#96): the org's outside creators ranked by deterministic momentum and rated
for brand safety. The model only returns flags with quotes; code checks every quote and
computes every number."""

import json
import re
import sqlite3
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal, cast

from pydantic import BaseModel

from app.config import FutureStarsConfig, load_pricing
from app.models.schemas import (
    AdRating,
    AdReason,
    CreatorSummary,
    FutureStar,
    FutureStars,
    Momentum,
    NotEnoughData,
    Platform,
)
from app.services.creators import (
    EXPOSURE_SELECT,
    creator_summary,
    exposure_from_row,
    local_day,
    posts_per_week,
)
from app.services.detection import post_text
from app.services.llm import LlmValidationError, ModelClient, call_llm
from app.services.severity import SAFETY_HARD_CONFIDENCE, SAFETY_WINDOW_DAYS, age_days

PLATFORM_ORDER: tuple[Platform, ...] = ("youtube", "tiktok", "instagram")


# --- Momentum -------------------------------------------------------------------------


def momentum_views(
    conn: sqlite3.Connection, creator_id: int, today: date, cfg: FutureStarsConfig
) -> tuple[Platform | None, list[int]]:
    """Views of the main platform's eligible posts, newest first. Eligible: dated, with views,
    and at least `min_post_age_days` old (fresh posts are still collecting views). The main
    platform has the most eligible posts; ties go by `PLATFORM_ORDER`."""
    rows = conn.execute(
        "SELECT platform, posted_at, views FROM content_items"
        " WHERE creator_id = ? AND posted_at IS NOT NULL AND views IS NOT NULL"
        " ORDER BY posted_at DESC, id DESC",
        (creator_id,),
    ).fetchall()
    last_day = today - timedelta(days=cfg.min_post_age_days)
    by_platform: dict[Platform, list[int]] = {p: [] for p in PLATFORM_ORDER}
    for r in rows:
        if r["platform"] in by_platform and local_day(r["posted_at"]) <= last_day:
            by_platform[r["platform"]].append(int(r["views"]))
    main = max(PLATFORM_ORDER, key=lambda p: (len(by_platform[p]), -PLATFORM_ORDER.index(p)))
    if not by_platform[main]:
        return None, []
    return main, by_platform[main]


def compute_momentum(
    views: Sequence[int],
    posts_per_week: float | None,
    comments_to_views: float | None,
    cfg: FutureStarsConfig,
) -> Momentum | None:
    """Median views of the newest `window_posts` posts against the window before them, plus
    capped cadence and engagement. `None` with fewer than `min_posts` posts or a previous
    median of 0 (not enough data, never a division error)."""
    if len(views) < cfg.min_posts:
        return None
    w = cfg.window_posts
    newest = round(statistics.median(views[:w]))
    previous = round(statistics.median(views[w : 2 * w]))
    if previous == 0:
        return None
    growth = newest / previous - 1
    cadence = min((posts_per_week or 0) / cfg.cadence_target_per_week, 1)
    engagement = min((comments_to_views or 0) / cfg.engagement_target, 1)
    weights = cfg.weights
    score = weights.growth * growth + weights.cadence * cadence + weights.engagement * engagement
    return Momentum(
        score=round(score, 4),
        growth_pct=round(growth * 100, 1),
        newest_median_views=newest,
        previous_median_views=previous,
        posts_per_week=posts_per_week,
        comments_to_views=comments_to_views,
    )


# --- Ledger reasons -------------------------------------------------------------------


def ledger_reasons(
    conn: sqlite3.Connection, org_id: int, creator_id: int, today: date, cfg: FutureStarsConfig
) -> tuple[list[AdReason], list[AdReason]]:
    """(reasons against, reasons in favour) from the evidence ledger, each with its post URL
    and ledger row. Against: `safety_risk` rows and paid posts in restricted categories
    within the safety window. In favour: one reason per brand that already paid the creator
    outside the restricted categories (newest post), at any age."""
    rows = conn.execute(
        EXPOSURE_SELECT + " WHERE b.creator_id = ? AND c.org_id = ?"
        " AND b.exposure_type IN ('safety_risk', 'paid_ad')"
        " ORDER BY b.posted_at DESC, b.id DESC",
        (creator_id, org_id),
    ).fetchall()
    against: list[AdReason] = []
    favour: dict[str, AdReason] = {}
    for row in rows:
        e = exposure_from_row(row, "")
        age = age_days(e.posted_at, today)
        recent = age <= SAFETY_WINDOW_DAYS
        if e.exposure_type == "safety_risk":
            if recent:
                hard = (e.confidence or 0.0) >= SAFETY_HARD_CONFIDENCE
                against.append(
                    AdReason(
                        kind="safety_risk",
                        level="no" if hard else "caution",
                        text=f"Safety risk ({e.category}) in a post {age} days ago",
                        post_url=e.post_url,
                        quote=e.matched_text,
                        exposure_id=e.id,
                    )
                )
        elif e.category in cfg.restricted_categories:
            if recent:
                against.append(
                    AdReason(
                        kind="restricted_paid",
                        level="caution",
                        text=f"Paid {e.brand} post ({e.category}) {age} days ago",
                        post_url=e.post_url,
                        exposure_id=e.id,
                        brand=e.brand,
                    )
                )
        elif e.brand not in favour:
            favour[e.brand] = AdReason(
                kind="paid_brand",
                level="favour",
                text=f"Already paid by {e.brand}",
                post_url=e.post_url,
                exposure_id=e.id,
                brand=e.brand,
            )
    return against, list(favour.values())


# --- Brand-safety model check ---------------------------------------------------------

FlagKind = Literal[
    "explicit_language",
    "sexual_content",
    "hate",
    "drugs",
    "violence",
    "gambling",
    "alcohol",
    "other",
]

KIND_LABEL: dict[FlagKind, str] = {
    "explicit_language": "Explicit language",
    "sexual_content": "Sexual content",
    "hate": "Hate speech",
    "drugs": "Drugs",
    "violence": "Violence",
    "gambling": "Gambling",
    "alcohol": "Alcohol",
    "other": "Brand-safety concern",
}


class ContentFlag(BaseModel):
    """LLM schema: one brand-safety problem, quoted from one post."""

    post_url: str
    quote: str
    kind: FlagKind
    severity: Literal["severe", "mild"]


class AdFriendlinessCheck(BaseModel):
    """LLM schema: no numbers, no free text beyond the quotes."""

    flags: list[ContentFlag]


@dataclass(frozen=True)
class PostText:
    url: str
    text: str


def check_source(
    conn: sqlite3.Connection, creator_id: int, cfg: FutureStarsConfig
) -> list[PostText]:
    """The newest `check_posts` posts on any platform with their title, caption, hashtags and
    transcript summary; posts with no text are skipped."""
    rows = conn.execute(
        "SELECT url, title, caption, hashtags_json, transcript_summary FROM content_items"
        " WHERE creator_id = ? ORDER BY posted_at IS NULL, posted_at DESC, id DESC LIMIT ?",
        (creator_id, cfg.check_posts),
    ).fetchall()
    posts: list[PostText] = []
    for r in rows:
        hashtags = cast(list[str], json.loads(r["hashtags_json"] or "[]"))
        parts = [post_text(r["title"], r["caption"], hashtags), r["transcript_summary"]]
        text = "\n".join(p for p in parts if p and p.strip())
        if text:
            posts.append(PostText(r["url"], text))
    return posts


def render_source(posts: Sequence[PostText]) -> str:
    return "\n\n".join(f"[{p.url}]\n{p.text}" for p in posts)


def fold(text: str) -> str:
    """Case folded, whitespace collapsed: a quote matches whatever its case or line breaks."""
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_check(posts: Sequence[PostText]) -> Callable[[AdFriendlinessCheck], None]:
    """Rejects a flag whose post was not shown or whose quote is not in that post's text."""
    texts = {p.url: fold(p.text) for p in posts}

    def check(answer: AdFriendlinessCheck) -> None:
        for flag in answer.flags:
            if flag.post_url not in texts:
                raise ValueError(f"post_url {flag.post_url!r} is not one of the posts shown")
            quote = fold(flag.quote)
            if not quote:
                raise ValueError("a flag has an empty quote")
            if quote not in texts[flag.post_url]:
                raise ValueError(
                    f"quote {flag.quote!r} is not in the text of {flag.post_url}: copy it verbatim"
                )

    return check


def check_creator(
    conn: sqlite3.Connection, creator_id: int, cfg: FutureStarsConfig, client: ModelClient
) -> list[AdReason] | None:
    """The model's brand-safety flags as reasons, each with its post URL and verified quote.
    `[]` without asking when no post has text; `None` when the answer failed validation twice
    (the creator stays unchecked). Cached per post text, so a rerun makes no call."""
    posts = check_source(conn, creator_id, cfg)
    if not posts:
        return []
    try:
        answer = call_llm(
            "ad_friendliness",
            render_source(posts),
            AdFriendlinessCheck,
            client=client,
            check=quote_check(posts),
        )
    except LlmValidationError:
        return None
    return [
        AdReason(
            kind="content_flag",
            level="no" if flag.severity == "severe" else "caution",
            text=f"{KIND_LABEL[flag.kind]} in a post",
            post_url=flag.post_url,
            quote=flag.quote,
        )
        for flag in answer.flags
    ]


# --- The run --------------------------------------------------------------------------

NOT_CHECKED = AdReason(
    kind="not_checked", level="caution", text="Not checked by the brand-safety model yet"
)


def rating(reasons: Sequence[AdReason]) -> AdRating:
    levels = {r.level for r in reasons}
    if "no" in levels:
        return "no"
    if "caution" in levels:
        return "caution"
    return "yes"


def run_future_stars(
    conn: sqlite3.Connection,
    org_id: int,
    today: date,
    now: datetime,
    client: ModelClient,
    cfg: FutureStarsConfig | None = None,
) -> FutureStars:
    """Ranks the org's outside creators by momentum, checks the top `max_llm_creators` with the
    model, rates every one and stores the snapshot (replacing the last). A `no` creator is
    never recommended. LLM errors other than a twice-failed validation propagate."""
    cfg = cfg or load_pricing().future_stars
    ids = [
        int(r["id"])
        for r in conn.execute(
            "SELECT id FROM creators WHERE org_id = ? AND is_roster = 0 ORDER BY id", (org_id,)
        ).fetchall()
    ]
    candidates: list[tuple[CreatorSummary, Platform, Momentum]] = []
    not_enough: list[NotEnoughData] = []
    for creator_id in ids:
        summary = creator_summary(conn, creator_id, today)
        platform, views = momentum_views(conn, creator_id, today, cfg)
        momentum = compute_momentum(
            views, posts_per_week(conn, creator_id), summary.comments_to_views, cfg
        )
        if platform is None or momentum is None:
            not_enough.append(
                NotEnoughData(creator=summary, posts_count=len(views), needed=cfg.min_posts)
            )
        else:
            candidates.append((summary, platform, momentum))
    candidates.sort(key=lambda c: (-c[2].score, c[0].name.casefold(), c[0].id))

    result = FutureStars(ran_at=now, not_enough_data=not_enough)
    for position, (summary, platform, momentum) in enumerate(candidates):
        against, favour = ledger_reasons(conn, org_id, summary.id, today, cfg)
        flags = (
            check_creator(conn, summary.id, cfg, client)
            if position < cfg.max_llm_creators
            else None
        )
        reasons = against + (flags if flags is not None else [NOT_CHECKED])
        star = FutureStar(
            creator=summary,
            platform=platform,
            momentum=momentum,
            rating=rating(reasons),
            reasons=reasons,
            in_favour=favour,
            model_checked=flags is not None,
        )
        (result.not_recommended if star.rating == "no" else result.recommended).append(star)
    conn.execute(
        "INSERT OR REPLACE INTO future_star_runs (org_id, ran_at, result_json) VALUES (?, ?, ?)",
        (org_id, now.isoformat(), result.model_dump_json()),
    )
    conn.commit()
    return result


def load_future_stars(conn: sqlite3.Connection, org_id: int) -> FutureStars:
    """The org's last stored run; empty lists and `ran_at = None` before the first."""
    row = conn.execute(
        "SELECT result_json FROM future_star_runs WHERE org_id = ?", (org_id,)
    ).fetchone()
    return FutureStars.model_validate_json(row["result_json"]) if row else FutureStars()
