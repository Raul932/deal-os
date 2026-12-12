"""Who watches a creator: an audience estimated by the LLM from top YouTube comments, stored
as aggregates only (shares, confidence, sentiment), never anything about one commenter."""

import json
import re
import sqlite3
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Self, get_args

from chromadb import Collection
from pydantic import model_validator

from app.models.schemas import AgeBand, Audience, AudienceEstimate, ParsedBrief
from app.services.creators import parse_audience
from app.services.llm import ModelClient, call_llm
from app.services.orgs import find_sponsor
from app.services.severity import SAFETY_HARD_CONFIDENCE
from app.services.vectors import upsert_comments
from app.services.youtube import Comment, YouTubeClient, YouTubeError

AGE_BANDS: tuple[str, ...] = ("13-17", "18-24", "25-34", "35+")
SAMPLE_SIZE = 300
COMMENT_CHARS = 300
AGE_SUM_RANGE = (0.95, 1.05)
COUNTRY_KEY = re.compile(r"^(?:[A-Za-z]{2}|OTHER)$")


class CheckedAudienceEstimate(AudienceEstimate):
    """`AudienceEstimate` with its ranges checked, so a bad answer triggers the retry."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        ages = self.age_band_shares
        if set(ages) != set(AGE_BANDS):
            raise ValueError(f"age_band_shares needs exactly the keys {', '.join(AGE_BANDS)}")
        low, high = AGE_SUM_RANGE
        if not low <= sum(ages.values()) <= high:
            raise ValueError("age_band_shares must sum to 1")
        for name, shares in (
            ("country_shares", self.country_shares),
            ("language_mix", self.language_mix),
        ):
            if shares and not low <= sum(shares.values()) <= high:
                raise ValueError(f"{name} must sum to 1")
        bad_countries = [k for k in self.country_shares if not COUNTRY_KEY.match(k)]
        if bad_countries:
            raise ValueError(f"country_shares keys must be ISO-2 codes or OTHER: {bad_countries}")
        for name, shares in (
            ("age_band_shares", ages),
            ("country_shares", self.country_shares),
            ("language_mix", self.language_mix),
        ):
            if any(not 0 <= v <= 1 for v in shares.values()):
                raise ValueError(f"{name} values must be between 0 and 1")
        if not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if not -1 <= self.sentiment <= 1:
            raise ValueError("sentiment must be between -1 and 1")
        return self


def sample_comments(comments_by_video: Sequence[Sequence[Comment]]) -> list[str]:
    """Up to `SAMPLE_SIZE` comment texts, round-robin over the videos (in the order given,
    newest first): every video's top comment, then every second one, and so on. Whitespace is
    collapsed and each text is cut to `COMMENT_CHARS`. Deterministic, so the LLM cache hits."""
    sample: list[str] = []
    depth = max((len(v) for v in comments_by_video), default=0)
    for rank in range(depth):
        for video in comments_by_video:
            if rank < len(video):
                sample.append(" ".join(video[rank].text.split())[:COMMENT_CHARS])
                if len(sample) == SAMPLE_SIZE:
                    return sample
    return sample


def _normalised_ages(shares: dict[str, float]) -> dict[str, float]:
    """Shares rounded to 4 places that sum to 1; the remainder goes to the largest band."""
    scaled = {band: round(shares[band], 4) for band in AGE_BANDS if band in shares}
    largest = max(scaled, key=lambda band: scaled[band])
    rest = sum(v for band, v in scaled.items() if band != largest)
    scaled[largest] = round(1 - rest, 4)
    return scaled


def estimate_audience(comments: Sequence[str], *, client: ModelClient | None = None) -> Audience:
    """One fast-tier call over the comment sample. Raises `LlmValidationError` when the answer
    fails the checks twice."""
    user = "Comments:\n" + "\n".join(f"- {c}" for c in comments)
    estimate = call_llm("audience_estimate", user, CheckedAudienceEstimate, client=client)
    return Audience(
        source="estimated",
        age_band_shares=_normalised_ages(estimate.age_band_shares),
        country_shares={k.upper(): v for k, v in estimate.country_shares.items()},
        language_mix=estimate.language_mix,
        sentiment=estimate.sentiment,
        confidence=estimate.confidence,
    )


def store_estimate(conn: sqlite3.Connection, creator_id: int, audience: Audience) -> None:
    """Writes the estimate. The age and country columns and `audience_source` change only for
    a creator without a verified audience: verified data is never overwritten by an
    estimate."""
    unverified = "verified_audience_json IS NULL"
    conn.execute(
        "UPDATE creators SET estimated_audience_json = ?,"
        f" audience_age_json = CASE WHEN {unverified} THEN ? ELSE audience_age_json END,"
        f" diaspora_json = CASE WHEN {unverified} THEN ? ELSE diaspora_json END,"
        f" audience_source = CASE WHEN {unverified} THEN 'estimated' ELSE audience_source END"
        " WHERE id = ?",
        (
            audience.model_dump_json(),
            json.dumps(audience.age_band_shares),
            json.dumps(audience.country_shares),
            creator_id,
        ),
    )
    conn.commit()


def creator_audience(row: sqlite3.Row) -> Audience | None:
    """The creator's audience: verified first, else the estimate, else None."""
    return parse_audience(row["verified_audience_json"], "verified") or parse_audience(
        row["estimated_audience_json"], "estimated"
    )


# --- The bulk run ------------------------------------------------------------------------

VIDEOS_PER_CREATOR = 10


@dataclass
class AudienceReport:
    creator: str
    videos: int
    comments: int
    estimated: bool
    error: str | None


@dataclass
class _Fetched:
    comments: list[list[Comment]]
    audience: Audience | None = None
    error: str | None = None


def _video_ids(conn: sqlite3.Connection, creator_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT external_id FROM content_items WHERE creator_id = ? AND platform = 'youtube'"
        " ORDER BY posted_at IS NULL, posted_at DESC, id DESC LIMIT ?",
        (creator_id, VIDEOS_PER_CREATOR),
    ).fetchall()
    return [r["external_id"] for r in rows]


def _error_text(error: Exception) -> str:
    return str(error) or type(error).__name__


def _fetch_and_estimate(
    youtube: YouTubeClient, video_ids: Sequence[str], client: ModelClient | None
) -> _Fetched:
    """Runs on a worker thread: network only, no database."""
    comments: list[list[Comment]] = []
    errors: list[str] = []
    for video_id in video_ids:
        try:
            comments.append(youtube.top_comments(video_id))
        except YouTubeError as error:  # one failing video never loses the others
            errors.append(f"{video_id}: {_error_text(error)}")
    fetched = _Fetched(comments)
    if errors:
        fetched.error = "; ".join(errors)
    sample = sample_comments(comments)
    if sample:
        try:
            fetched.audience = estimate_audience(sample, client=client)
        except Exception as error:  # one creator's LLM failure never stops the run
            fetched.error = "; ".join(filter(None, [fetched.error, _error_text(error)]))
    return fetched


def index_audience(
    conn: sqlite3.Connection,
    creators: Sequence[sqlite3.Row],
    youtube: YouTubeClient,
    *,
    collection: Collection,
    client: ModelClient | None = None,
    workers: int = 8,
) -> list[AudienceReport]:
    """For each creator: the top comments of their newest YouTube videos into Chroma, and an
    audience estimate onto `creators`. Fetching and the LLM run on `workers` threads; SQLite
    and Chroma are written on this thread only. One creator's error goes into its report and
    never touches `index_status`; a creator without comments gets no estimate."""
    jobs = [(row, _video_ids(conn, row["id"])) for row in creators]
    reports: list[AudienceReport] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_and_estimate, youtube, ids, client) for _, ids in jobs]
        for (row, ids), future in zip(jobs, futures, strict=True):
            report = AudienceReport(row["name"], len(ids), 0, False, None)
            reports.append(report)
            try:
                fetched = future.result()
                report.error = fetched.error
                if fetched.audience is not None:
                    # stored first: a Chroma failure must not lose the computed estimate
                    store_estimate(conn, row["id"], fetched.audience)
                    report.estimated = True
                flat = [c for video in fetched.comments for c in video]
                try:
                    report.comments = upsert_comments(collection, row["id"], flat)
                except Exception as error:  # the estimate is already stored
                    report.error = "; ".join(
                        filter(None, [report.error, f"comments not indexed: {_error_text(error)}"])
                    )
            except Exception as error:  # one creator's failure never stops the run
                report.error = _error_text(error)
    return reports


# --- Audience fit and the under-18 limit in the match score ------------------------------

UNDER18_HARD_CONFIDENCE = SAFETY_HARD_CONFIDENCE  # as safety_risk: below it, a Soft Warning
AUDIENCE_FIT_WEIGHT = 0.40
MOMENTUM_WEIGHT = 0.25
UNKNOWN_FIT = 0.5  # no audience data: neither rewarded nor punished
DEFAULT_UNDER18_MAX_SHARE = 0.10
ADULT_ONLY_PREFIX = "18+ only"


def audience_fit(
    audience: Audience | None, target_bands: Sequence[str], target_countries: Sequence[str]
) -> float | None:
    """(Share of the audience in the target age bands) × (share in the target countries), to
    4 places. No target bands, no target countries or no country shares make that factor 1.
    None without an audience."""
    if audience is None:
        return None
    ages = (
        sum(audience.age_band_shares.get(band, 0.0) for band in dict.fromkeys(target_bands))
        if target_bands
        else 1.0
    )
    countries = (
        sum(
            audience.country_shares.get(code, 0.0)
            for code in dict.fromkeys(c.upper() for c in target_countries)
        )
        if target_countries and audience.country_shares
        else 1.0
    )
    return round(min(1.0, max(0.0, ages * countries)), 4)


def under18_share(audience: Audience) -> float | None:
    """The "13-17" share; None (unknown, never 0%) when the audience has no such band."""
    return audience.age_band_shares.get("13-17")


TARGET_AGE_MIN_SHARE = 0.20
TARGET_COUNTRY_MIN_SHARE = 0.10


def combined_target(weighted: Sequence[tuple[Audience, int]]) -> tuple[list[AgeBand], list[str]]:
    """The target of a group of creators: their audiences averaged with each weighted by its
    views (0 views counts as 1). The age bands with a combined share ≥ 0.20, in age order, and
    the countries with a share ≥ 0.10, highest first, `OTHER` dropped. Empty without data."""
    total = sum(max(views, 1) for _, views in weighted)
    if not total:
        return [], []
    ages: dict[str, float] = {}
    countries: dict[str, float] = {}
    for audience, views in weighted:
        w = max(views, 1) / total
        for band, share in audience.age_band_shares.items():
            ages[band] = ages.get(band, 0.0) + share * w
        for code, share in audience.country_shares.items():
            key = code.upper()
            countries[key] = countries.get(key, 0.0) + share * w
    bands = [b for b in get_args(AgeBand) if ages.get(b, 0.0) >= TARGET_AGE_MIN_SHARE]
    codes = sorted(
        (c for c, s in countries.items() if c != "OTHER" and s >= TARGET_COUNTRY_MIN_SHARE),
        key=lambda c: (-countries[c], c),
    )
    return bands, codes


def brief_under18_limit(conn: sqlite3.Connection, org_id: int, brief: ParsedBrief) -> float | None:
    """The brief's own limit; failing that 10% when the brand's catalog entry is "18+ only"
    (beer, betting); else no limit. "18+ for credit products" sets none."""
    if brief.max_under18_share is not None:
        return brief.max_under18_share
    sponsor = find_sponsor(conn, org_id, brief.brand) if brief.brand else None
    restriction = (sponsor.age_restriction or "") if sponsor else ""
    if restriction.strip().casefold().startswith(ADULT_ONLY_PREFIX):
        return DEFAULT_UNDER18_MAX_SHARE
    return None
