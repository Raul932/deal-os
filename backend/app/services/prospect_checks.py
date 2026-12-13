"""Future Stars profile checks (#168): the queue file for a Chrome session, the import of the
check files it writes, and the verdict on what it saw.

The session only reads the page. Every number and the verdict come from `judge`, with the
thresholds in `future_stars.profile_check` in pricing.yaml. A null value is unknown: it skips
its own rule and never counts as 0. The verdict is computed when a prospect is read, so a
threshold change applies without a new import.

The content style (13 Dec) says what the posts show. Personal photos and clips, and edits set
to music, are Rejected: a brand does not pay for them. Chrome cannot hear audio, so "talks"
rests on what is visible: a face to camera, captions, a person speaking.

The ad risks (13 Dec) list what a brand would not put an ad next to. Any one seen rejects;
an empty list is ad-friendly; null is not checked. Profanity rests on captions, on-screen
text and subtitles, for the same reason.
"""

import json
import os
import re
import shutil
import sqlite3
import statistics
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.config import FutureStarsConfig, FutureStarsProfileCheck, data_dir, load_pricing
from app.models.schemas import (
    AccountKind,
    AdRisk,
    CheckImport,
    CheckQueue,
    ContentStyle,
    ProfileCheck,
    QueueItem,
    Verdict,
)
from app.services.cache import JsonValue, as_dict, as_int, as_list, as_str
from app.services.import_files import read_json

QUEUE_FILE = "queue.json"
MEDIA_FOLDER = "prospect_checks"  # under data/media
_ACCOUNT_KINDS: frozenset[str] = frozenset(get_args(AccountKind))
_CONTENT_STYLES: frozenset[str] = frozenset(get_args(ContentStyle))
_AD_RISKS: frozenset[str] = frozenset(get_args(AdRisk))
_HANDLE_FIELD: dict[str, str] = {
    "tiktok": "tiktok_handle",
    "youtube": "youtube_handle",
    "instagram": "instagram_handle",
}
# A file name from a check file: one path component. Handles can hold "..", as in
# "luca..777", so a name is not refused for that; it can never be "." or ".." itself.
_FILE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_TIKTOK_VIDEO = re.compile(r"tiktok\.com/@[^/?#]+/(?:video|photo)/(\d+)")
_TIKTOK_LAUNCH = datetime(2016, 1, 1, tzinfo=UTC)

REJECTED_KINDS: dict[AccountKind, str] = {
    "brand": "a brand",
    "fan_page": "a fan page",
    "repost_page": "a repost page",
}
REJECTED_STYLES: dict[ContentStyle, str] = {
    "personal": "Posts personal photos and clips, not content a brand pays for",
    "edits": "Posts edits set to music, with no voice of its own",
}
AD_RISK_WORDS: dict[AdRisk, str] = {
    "profanity": "profanity",
    "sexual": "sexual content",
    "violence": "violence",
    "drugs": "drugs",
    "alcohol_tobacco": "alcohol or tobacco",
    "gambling": "gambling",
    "politics": "politics",
    "hate": "hate",
    "dangerous": "dangerous stunts",
    "shock": "shock content",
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
    content_style: ContentStyle | None
    content_style_reason: str | None
    ad_risks: tuple[AdRisk, ...] | None  # () is ad-friendly; None is not checked
    ad_risks_reason: str | None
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
    if facts.content_style in REJECTED_STYLES:
        reasons.append(REJECTED_STYLES[facts.content_style])
    if facts.ad_risks:
        words = ", ".join(AD_RISK_WORDS[r] for r in facts.ad_risks)
        reasons.append(f"Not ad-friendly: {words}")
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
        if facts.content_style is None:
            doubts.append("Content style not checked yet")
        elif facts.content_style == "unclear":
            doubts.append("Content style unclear: not sure the creator talks or performs")
        if facts.ad_risks is None:
            doubts.append("Ad-friendliness not checked yet")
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
        content_style=facts.content_style,
        content_style_reason=facts.content_style_reason,
        ad_risks=None if facts.ad_risks is None else list(facts.ad_risks),
        ad_risks_reason=facts.ad_risks_reason,
        screenshot_url=facts.screenshot_url,
    )


# --- The queue file -------------------------------------------------------------------------


def checks_dir(org_id: int) -> Path:
    """The organisation's own folder: `queue.json` for the Chrome session, plus `results/` (the
    check files it writes), `screens/` (its screenshots) and `rejected/` (files the import
    refused, moved aside so the session writes them again)."""
    return data_dir() / "imports" / "chrome" / "prospect_checks" / str(org_id)


def results_dir(org_id: int) -> Path:
    return checks_dir(org_id) / "results"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_queue(
    conn: sqlite3.Connection, org_id: int, now: datetime, cfg: FutureStarsConfig | None = None
) -> CheckQueue:
    """The first `queue_size` prospects in list order that are not dismissed, have no check and
    have a handle on their own platform (a YouTube channel id counts). Overwrites the org's
    `queue.json`; the file is camelCase JSON."""
    from app.services.prospects import list_prospects, profile_url  # it imports this module

    cfg = cfg or load_pricing().future_stars
    items: list[QueueItem] = []
    for p in list_prospects(conn, org_id, cfg=cfg):
        if len(items) >= cfg.profile_check.queue_size:
            break
        if p.status == "dismissed" or p.check is not None:
            continue
        handles = p.handles.model_dump()
        handle = _bare(handles.get(_HANDLE_FIELD[p.platform]))
        if not handle and p.platform == "youtube":
            handle = _bare(handles.get("youtube_channel_id"))  # the channel id stands in
        url = profile_url(p.platform, handles)
        if not handle or url is None:
            continue
        items.append(
            QueueItem(
                prospect_id=p.id,
                platform=p.platform,
                handle=handle,
                profile_url=url,
                followers_stored=p.followers,
            )
        )
    body = {
        "preparedAt": now.isoformat(),
        "prospects": [
            {
                "prospectId": i.prospect_id,
                "platform": i.platform,
                "handle": i.handle,
                "profileUrl": i.profile_url,
                "followersStored": i.followers_stored,
            }
            for i in items
        ],
    }
    path = checks_dir(org_id) / QUEUE_FILE
    _write_atomic(path, json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    return CheckQueue(
        prepared_at=now, path=path.relative_to(data_dir()).as_posix(), prospects=items
    )


# --- The import -----------------------------------------------------------------------------


def tiktok_posted_on(url: str) -> date | None:
    """The upload date (UTC) of a TikTok video from its URL: the top 32 bits of the video id
    are its Unix upload time. None for another platform, an unparseable URL or a time before
    TikTok."""
    match = _TIKTOK_VIDEO.search(url)
    if match is None:
        return None
    try:
        uploaded = datetime.fromtimestamp(int(match.group(1)) >> 32, UTC)
    except (OverflowError, OSError, ValueError):
        return None
    if uploaded < _TIKTOK_LAUNCH or uploaded > datetime.now(UTC) + timedelta(days=1):
        return None
    return uploaded.date()


def _bare(handle: str | None) -> str | None:
    text = (handle or "").strip().lstrip("@").strip()
    return text or None


def _bool(value: JsonValue) -> bool | None:
    return value if isinstance(value, bool) else None


def _date(value: JsonValue) -> date | None:
    text = as_str(value)
    try:
        return date.fromisoformat(text[:10]) if text else None
    except ValueError:
        return None


def _checked_at(value: JsonValue) -> datetime | None:
    """An ISO 8601 time; one with no offset is read as UTC."""
    text = as_str(value)
    if text is None:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_AGO = re.compile(r"(\d+)\s*(second|minute|hour|day|week|month|year)s?\s+ago", re.IGNORECASE)
_AGO_DAYS = {"second": 0, "minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}


def posted_ago_to_date(text: str | None, checked_on: date) -> date | None:
    """The date a relative text such as "2 weeks ago" names, counted back from the day of the
    check. A month is 30 days and a year 365 (the page does not say more). None for text this
    does not read ("yesterday", "Streamed live"): that post stays undated."""
    match = _AGO.search(text or "")
    if match is None:
        return None
    try:
        return checked_on - timedelta(days=int(match.group(1)) * _AGO_DAYS[match.group(2).lower()])
    except OverflowError:
        return None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=False)


class CheckFilePost(_Strict):
    url: str
    posted_at: str | None = Field(default=None, alias="postedAt")
    posted_ago: str | None = Field(default=None, alias="postedAgo")  # the page's raw text
    views: int | None = None
    paid_label: bool | None = Field(default=None, alias="paidLabel")

    @field_validator("posted_at")
    @classmethod
    def _iso_date(cls, value: str | None) -> str | None:
        if value is not None and _date(value) is None:
            raise ValueError("not a YYYY-MM-DD date")
        return value


class CheckFile(_Strict):
    """One check file, as the Chrome session writes it. Any other field, or a value of another
    type ("private": "true"), makes the file invalid."""

    prospect_id: int = Field(alias="prospectId")
    platform: Literal["tiktok", "youtube", "instagram"]
    handle: str
    profile_url: str | None = Field(default=None, alias="profileUrl")
    checked_at: str = Field(alias="checkedAt")
    found: bool
    private: bool | None = None
    followers: int | None = None
    account_kind: AccountKind | None = Field(default=None, alias="accountKind")
    account_kind_reason: str | None = Field(default=None, alias="accountKindReason")
    romanian: bool | None = None
    romanian_reason: str | None = Field(default=None, alias="romanianReason")
    content_style: ContentStyle | None = Field(default=None, alias="contentStyle")
    content_style_reason: str | None = Field(default=None, alias="contentStyleReason")
    ad_risks: list[str] | None = Field(default=None, alias="adRisks")
    ad_risks_reason: str | None = Field(default=None, alias="adRisksReason")
    posts: list[CheckFilePost] = []
    screenshot: str | None = None

    @field_validator("checked_at")
    @classmethod
    def _iso_time(cls, value: str) -> str:
        if _checked_at(value) is None:
            raise ValueError("not an ISO 8601 time")
        return value


def _problem(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in e['loc']) or 'file'}: {e['msg']}"
        for e in error.errors(include_url=False)
    )


def _ad_risks(value: object) -> list[str] | None:
    """The risk names once each, in the file's order. None when the value is not a list or holds
    a name that is not known: the check did not look, or looked and said something this code
    cannot read, so the creator must not count as ad-friendly."""
    if not isinstance(value, list):
        return None
    risks: list[str] = []
    for item in cast(list[object], value):
        if not isinstance(item, str) or item not in _AD_RISKS:
            return None
        if item not in risks:
            risks.append(item)
    return risks


def _stored_ad_risks(body: CheckFile) -> tuple[str | None, str | None]:
    """The ad risks and their reason as stored. A list with an unknown name is stored as not
    checked, and the raw names stay in the reason."""
    if body.ad_risks is None:
        return None, body.ad_risks_reason
    risks = _ad_risks(body.ad_risks)
    if risks is not None:
        return json.dumps(risks), body.ad_risks_reason
    names = ", ".join(body.ad_risks)
    reason = f"Unknown risk names: {names}"
    return None, f"{body.ad_risks_reason} ({reason})" if body.ad_risks_reason else reason


def _posts(posts: list[CheckFilePost], checked_on: date) -> list[dict[str, JsonValue]]:
    """The posts as stored. A post's date is the one it gives, else the one in a TikTok video
    id, else the one its relative text ("2 weeks ago") names from the day of the check."""
    stored: list[dict[str, JsonValue]] = []
    for raw in posts:
        posted = (
            _date(raw.posted_at)
            or tiktok_posted_on(raw.url)
            or posted_ago_to_date(raw.posted_ago, checked_on)
        )
        stored.append(
            {
                "url": raw.url,
                "postedAt": posted.isoformat() if posted else None,
                "views": raw.views,
                "paidLabel": raw.paid_label,
            }
        )
    return stored


def _file_name(value: JsonValue) -> str | None:
    """The screenshot's file name: the last part of the path the file gives, which tolerates a
    `screens/` prefix. None when any part is `.` or `..` or the name has other characters."""
    text = as_str(value)
    if text is None:
        return None
    parts = re.split(r"[\\/]", text)
    if any(part in (".", "..") for part in parts):
        return None
    name = parts[-1]
    if name in (".", "..") or not _FILE_NAME.fullmatch(name):
        return None
    return name


def _inside(base: Path, name: str) -> Path | None:
    path = base / name
    try:
        if not path.resolve().is_relative_to(base.resolve()):
            return None
    except OSError:
        return None
    return path


def _copy_screenshot(org_id: int, value: JsonValue) -> str | None:
    """The screenshot's path under the data folder (`media/prospect_checks/<name>`) once copied
    there, or None: no name, an unsafe name or no such file. Never raises."""
    name = _file_name(value)
    if name is None:
        return None
    source = _inside(checks_dir(org_id) / "screens", name)
    target_dir = data_dir() / "media" / MEDIA_FOLDER
    target = _inside(target_dir, name)
    if source is None or target is None or not source.is_file():
        return None
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    except OSError:
        return None
    return f"media/{MEDIA_FOLDER}/{name}"


def _prospect_handles(row: sqlite3.Row) -> set[str]:
    """The prospect's own handle on its platform, bare and lower case. A YouTube prospect may
    also be named by its channel id."""
    names = [row[_HANDLE_FIELD[row["platform"]]]]
    if row["platform"] == "youtube":
        names.append(row["youtube_channel_id"])
    return {bare.lower() for name in names if (bare := _bare(name))}


def _import_one(conn: sqlite3.Connection, org_id: int, path: Path, warnings: list[str]) -> bool:
    """Stores one check file. False, with a warning, when it is skipped."""
    data = read_json(path, warnings)
    if data is None:
        return False

    def skip(reason: str) -> bool:
        warnings.append(f"{path.name}: {reason}, skipped")
        return False

    try:
        body = CheckFile.model_validate(data, strict=True)
    except ValidationError as error:
        return skip(_problem(error))
    prospect_id = body.prospect_id
    row = conn.execute(
        "SELECT platform, status, youtube_channel_id, youtube_handle, tiktok_handle,"
        " instagram_handle FROM star_prospects WHERE id = ? AND org_id = ?",
        (prospect_id, org_id),
    ).fetchone()
    if row is None:
        return skip(f"prospect {prospect_id} is not a prospect of this organisation")
    if row["status"] == "dismissed":
        return skip(f"prospect {prospect_id} is dismissed")
    if body.platform != row["platform"]:
        return skip(f"platform {body.platform} is not the prospect's platform ({row['platform']})")
    if (_bare(body.handle) or "").lower() not in _prospect_handles(row):
        return skip(f"handle {body.handle} is not the handle of prospect {prospect_id}")
    checked_at = _checked_at(body.checked_at)
    if checked_at is None:  # the model checked it
        return skip("checkedAt is not an ISO 8601 time")
    stored = conn.execute(
        "SELECT checked_at FROM star_prospect_checks WHERE prospect_id = ?", (prospect_id,)
    ).fetchone()
    if stored is not None:
        stored_at = _checked_at(stored["checked_at"])
        if stored_at is not None and checked_at < stored_at:
            return skip(f"older than the stored check of {stored['checked_at']}")
    ad_risks_json, ad_risks_reason = _stored_ad_risks(body)
    conn.execute(
        "INSERT INTO star_prospect_checks (prospect_id, checked_at, found, private, followers,"
        " account_kind, account_kind_reason, romanian, romanian_reason, content_style,"
        " content_style_reason, ad_risks_json, ad_risks_reason, posts_json, screenshot_rel)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(prospect_id) DO UPDATE SET checked_at = excluded.checked_at,"
        " found = excluded.found, private = excluded.private, followers = excluded.followers,"
        " account_kind = excluded.account_kind,"
        " account_kind_reason = excluded.account_kind_reason, romanian = excluded.romanian,"
        " romanian_reason = excluded.romanian_reason, content_style = excluded.content_style,"
        " content_style_reason = excluded.content_style_reason,"
        " ad_risks_json = excluded.ad_risks_json, ad_risks_reason = excluded.ad_risks_reason,"
        " posts_json = excluded.posts_json,"
        " screenshot_rel = excluded.screenshot_rel",
        (
            prospect_id,
            checked_at.isoformat(),
            body.found,
            body.private is True,  # null on a login wall: not seen as private
            body.followers,
            body.account_kind,
            body.account_kind_reason,
            body.romanian,
            body.romanian_reason,
            body.content_style,
            body.content_style_reason,
            ad_risks_json,
            ad_risks_reason,
            json.dumps(_posts(body.posts, checked_at.date()), ensure_ascii=False),
            _copy_screenshot(org_id, body.screenshot),
        ),
    )
    return True


def _move_aside(org_id: int, path: Path) -> bool:
    """Moves a refused file to `rejected/`, so the session no longer finds it in `results/` and
    checks the prospect again. False when the move fails."""
    target = checks_dir(org_id) / "rejected"
    try:
        target.mkdir(parents=True, exist_ok=True)
        os.replace(path, target / path.name)
    except OSError:
        return False
    return True


def import_checks(conn: sqlite3.Connection, org_id: int) -> CheckImport:
    """Reads every check file in the organisation's `results/` folder. A file is skipped with a
    warning when it is not valid (a field of the wrong type, an unknown field), names a prospect
    that is not this org's or is dismissed, has another platform or another handle than the
    prospect, or is older than the stored check. A skipped file is moved to `rejected/`, so the
    session checks that prospect again. A newer check replaces the stored one."""
    folder = results_dir(org_id)
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    warnings: list[str] = []
    loaded = skipped = 0
    for path in files:
        if _import_one(conn, org_id, path, warnings):
            loaded += 1
        else:
            skipped += 1
            if _move_aside(org_id, path) and warnings:
                warnings[-1] += " (moved to rejected/)"
    conn.commit()
    return CheckImport(loaded=loaded, skipped=skipped, warnings=warnings)


# --- The verdict on a stored check ----------------------------------------------------------


def load_check(
    conn: sqlite3.Connection,
    prospect_id: int,
    stored_followers: int | None,
    cfg: FutureStarsProfileCheck,
) -> ProfileCheck | None:
    """The verdict on the prospect's stored check, with today's thresholds; None when it has
    not been checked."""
    row = conn.execute(
        "SELECT * FROM star_prospect_checks WHERE prospect_id = ?", (prospect_id,)
    ).fetchone()
    if row is None:
        return None
    checked_at = _checked_at(row["checked_at"])
    if checked_at is None:
        return None
    posts = tuple(
        CheckPost(
            url=as_str(p.get("url")) or "",
            posted_at=_date(p.get("postedAt")),
            views=as_int(p.get("views")),
            paid_label=_bool(p.get("paidLabel")),
        )
        for p in (as_dict(item) for item in as_list(cast(JsonValue, json.loads(row["posts_json"]))))
    )
    kind = row["account_kind"]
    romanian = row["romanian"]
    style = row["content_style"]
    risks = None if row["ad_risks_json"] is None else _ad_risks(json.loads(row["ad_risks_json"]))
    facts = CheckFacts(
        checked_at=checked_at,
        found=bool(row["found"]),
        private=bool(row["private"]),
        followers=row["followers"],
        account_kind=cast(AccountKind, kind) if kind in _ACCOUNT_KINDS else None,
        account_kind_reason=row["account_kind_reason"],
        romanian=None if romanian is None else bool(romanian),
        romanian_reason=row["romanian_reason"],
        content_style=cast(ContentStyle, style) if style in _CONTENT_STYLES else None,
        content_style_reason=row["content_style_reason"],
        ad_risks=None if risks is None else tuple(cast(list[AdRisk], risks)),
        ad_risks_reason=row["ad_risks_reason"],
        posts=posts,
        screenshot_url=f"/{row['screenshot_rel']}" if row["screenshot_rel"] else None,
    )
    return judge(facts, stored_followers, cfg)
