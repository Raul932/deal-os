"""Post-campaign proof (#131 Part C, #41, #44): one creator's published post for a Won deal,
fetched fresh from the platform, checked and stored per deal and creator.

The checks: the tracked link and the promo code in the description or the transcript
(`check_tracking`, rules only); each mandatory message in the transcript or the description
(`check_messages`: a fuzzy pick of candidates, then one model call whose quotes are checked
against the text); the disclosure (`check_disclosure`, the platform's paid label or a strong
disclosure term, rules only); the comments about the sponsor and about the creator
(`split_sentiment`: one model call labels them, code counts the shares). The figures (views,
likes, comments, CPMs) come from the platform and `pricing.py`, never from a model.

`run_proof` reuses the Live URL Analyzer's fetch, transcript and detection code. A post on the
creator's own channel is stored and writes one paid exposure for the deal's brand to the ledger
(detector `proof`), so the brand's competitors see the cooldown; a post on another channel
writes nothing and the report says so."""

import difflib
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx2
from pydantic import BaseModel

from app.models.schemas import (
    Exposure,
    MessageCheck,
    Offer,
    ProofReport,
    ProofRequest,
    SentimentSplit,
)
from app.services import offers, pricing
from app.services.cache import CacheMissError, demo_mode
from app.services.content import IngestedPost, upsert_content_items
from app.services.creators import EXPOSURE_SELECT, exposure_from_row
from app.services.detection import (
    find_disclosures,
    fold,
    load_disclosure_terms,
    locate_quote,
    post_text,
    snippet,
)
from app.services.ledger import AudioDeps
from app.services.llm import LlmError, ModelClient, call_llm
from app.services.post_url import PostUrl, parse_post_url
from app.services.tiktok_apify import ApifyError, fetch_post
from app.services.transcripts import Chunk, chunk_transcript, get_transcript
from app.services.youtube import YouTubeClient, YouTubeError

# --- The checks ----------------------------------------------------------------------------

# Candidates per message for the model: the transcript pieces most like it, then the caption.
MESSAGE_CANDIDATES = 3
# The longest comment sent to the model, in characters.
COMMENT_CHARS = 500
PLATFORM_LABEL = "platform label"


class TrackingCheck(BaseModel):
    """Whether the post's text holds the creator's tracked link and promo code, with the text
    around the first hit."""

    link_found: bool
    code_found: bool
    quote: str | None


def _link_hit(folded: str, link: str) -> tuple[int, int] | None:
    """The first place the folded text holds the link's host and path in one word that also
    carries its `utm_source` value."""
    parts = urlsplit(link)
    host = (parts.hostname or "").lower().removeprefix("www.")
    needle = host + parts.path.rstrip("/").lower()
    sources = parse_qs(parts.query).get("utm_source", [])
    if not host or not sources:
        return None
    wanted = f"utm_source={sources[0].lower()}"
    for found in re.finditer(re.escape(needle), folded):
        end = found.end()
        word_end = next((i for i in range(end, len(folded)) if folded[i].isspace()), len(folded))
        word = folded[end:word_end]
        if re.search(re.escape(wanted) + r"(?![a-z0-9-])", word):
            return found.start(), found.end()
    return None


def check_tracking(text: str, link: str | None, code: str) -> TrackingCheck:
    """The code as a whole word, case and diacritics ignored; the link when one word of the text
    holds the landing page's host and path with the link's `utm_source` value. `quote` is the
    text around the first hit (`detection.snippet`), None when neither is found."""
    folded = fold(text)
    hits: list[tuple[int, int, str]] = []
    code_at = re.search(rf"(?<![a-z0-9]){re.escape(code.lower())}(?![a-z0-9])", folded)
    if code_at:
        hits.append((code_at.start(), code_at.end(), "promo code"))
    link_at = _link_hit(folded, link) if link else None
    if link_at:
        hits.append((link_at[0], link_at[1], "tracked link"))
    first = min(hits, default=None)
    return TrackingCheck(
        link_found=link_at is not None,
        code_found=code_at is not None,
        quote=snippet(text, first[0], first[1], first[2]) if first else None,
    )


def _norm(text: str) -> str:
    """Folded, only letters, digits and spaces, whitespace collapsed."""
    kept = "".join(c if c.isalnum() or c.isspace() else " " for c in fold(text))
    return " ".join(kept.split())


@dataclass(frozen=True)
class _Candidate:
    """A transcript piece (`chunk`) or the post's description (`chunk` None)."""

    chunk: Chunk | None
    text: str

    def locate(self, quote: str) -> tuple[bool, int | None]:
        """Whether the quote is in this candidate, and the second it begins at in the video."""
        if self.chunk is not None:
            second = locate_quote(self.chunk, quote)
            return second is not None, second
        needle = _norm(quote)
        return bool(needle) and f" {needle} " in f" {_norm(self.text)} ", None


def _candidates(message: str, chunks: Sequence[Chunk], caption: str) -> list[_Candidate]:
    target = _norm(message)

    def likeness(chunk: Chunk) -> float:
        return difflib.SequenceMatcher(None, target, _norm(chunk.text)).ratio()

    best = sorted(chunks, key=likeness, reverse=True)[:MESSAGE_CANDIDATES]
    found = [_Candidate(c, c.text) for c in sorted(best, key=lambda c: c.start_sec)]
    if caption.strip():
        found.append(_Candidate(None, caption))
    return found


class _MessageVerdict(BaseModel):
    message: int
    found: bool
    candidate: int | None = None
    quote: str | None = None


class _MessageVerdicts(BaseModel):
    """LLM schema (backend only): one verdict per mandatory message."""

    verdicts: list[_MessageVerdict]


def _clock(second: int) -> str:
    return f"{second // 60}:{second % 60:02d}"


def _messages_user_text(messages: Sequence[str], candidates: Sequence[list[_Candidate]]) -> str:
    parts: list[str] = []
    for i, (message, found) in enumerate(zip(messages, candidates, strict=True)):
        parts.append(f"MESSAGE {i}: {message}")
        for j, c in enumerate(found):
            if c.chunk is None:
                parts.append(f"CANDIDATE {j} (description)\n{c.text}")
            else:
                head = (
                    f"CANDIDATE {j} (video {_clock(c.chunk.start_sec)}-{_clock(c.chunk.end_sec)})"
                )
                lines = [f"[{int(line.start_sec)}] {line.text}" for line in c.chunk.lines]
                parts.append("\n".join([head, *lines]))
        parts.append("")
    return "\n".join(parts).strip()


def check_messages(
    messages: Sequence[str],
    chunks: Sequence[Chunk],
    caption: str,
    *,
    client: ModelClient | None = None,
) -> list[MessageCheck]:
    """Each mandatory message: the 3 transcript pieces most like it (`difflib` on folded text)
    and the caption are its candidates; one model call says for each message whether it is
    said or written, with the verbatim quote and the candidate it is in. A quote that is not in
    its candidate fails the check, so the model is asked again (`call_llm`'s retry). The second
    is the caption line where the quote begins; None for the description. No call when no
    message has a candidate."""
    if not messages:
        return []
    candidates = [_candidates(m, chunks, caption) for m in messages]
    if not any(candidates):
        return [MessageCheck(message=m, found=False) for m in messages]

    def check(answer: _MessageVerdicts) -> None:
        seen = sorted(v.message for v in answer.verdicts)
        if seen != list(range(len(messages))):
            raise ValueError("give exactly one verdict for every message, by its number")
        for v in answer.verdicts:
            if not v.found:
                continue
            found = candidates[v.message]
            if v.candidate is None or not 0 <= v.candidate < len(found) or not v.quote:
                raise ValueError(
                    f"message {v.message}: a found message needs its candidate and quote"
                )
            if not found[v.candidate].locate(v.quote)[0]:
                raise ValueError(
                    f"message {v.message}: the quote is not in candidate {v.candidate}; copy it"
                    " verbatim"
                )

    answer = call_llm(
        "proof_messages",
        _messages_user_text(messages, candidates),
        _MessageVerdicts,
        client=client,
        check=check,
    )
    by_index = {v.message: v for v in answer.verdicts}
    result: list[MessageCheck] = []
    for i, message in enumerate(messages):
        v = by_index[i]
        if not v.found or v.candidate is None or v.quote is None:
            result.append(MessageCheck(message=message, found=False))
            continue
        _, second = candidates[i][v.candidate].locate(v.quote)
        result.append(
            MessageCheck(message=message, found=True, quote=v.quote, timestamp_sec=second)
        )
    return result


def check_disclosure(post: IngestedPost) -> tuple[bool, str | None]:
    """The platform's paid label ("platform label"), else the first strong disclosure term in
    the post's text as written (`detection.find_disclosures`); (False, None) without either."""
    if post.is_sponsored:
        return True, PLATFORM_LABEL
    text = post_text(post.title, post.caption, post.hashtags)
    for hit in find_disclosures(text, load_disclosure_terms()):
        if hit.term.strength == "strong":
            return True, text[hit.start : hit.end]
    return False, None


Sentiment = Literal["positive", "neutral", "negative"]


class _CommentLabel(BaseModel):
    comment: int
    about: Literal["sponsor", "creator"]
    sentiment: Sentiment


class _CommentLabels(BaseModel):
    """LLM schema (backend only): one label per comment."""

    labels: list[_CommentLabel]


def _split(labels: Sequence[_CommentLabel]) -> SentimentSplit:
    total = len(labels)

    def share(kind: Sentiment) -> float:
        return round(sum(1 for x in labels if x.sentiment == kind) / total, 4) if total else 0.0

    return SentimentSplit(
        comments=total,
        positive=share("positive"),
        neutral=share("neutral"),
        negative=share("negative"),
    )


def split_sentiment(
    comments: Sequence[str], brand: str, *, client: ModelClient | None = None
) -> tuple[SentimentSplit, SentimentSplit]:
    """(about the sponsor, about the creator): one model call labels each comment with what it
    is about and its sentiment; code counts each side's shares (4 places, 0.0 with no comment
    on that side). No call without comments."""
    if not comments:
        return _split([]), _split([])
    user = f"BRAND: {brand}\n\n" + "\n".join(
        f"[{i}] {' '.join(text.split())[:COMMENT_CHARS]}" for i, text in enumerate(comments)
    )

    def check(answer: _CommentLabels) -> None:
        if sorted(x.comment for x in answer.labels) != list(range(len(comments))):
            raise ValueError("give exactly one label for every comment, by its number")

    answer = call_llm("proof_comments", user, _CommentLabels, client=client, check=check)
    sponsor = [x for x in answer.labels if x.about == "sponsor"]
    creator = [x for x in answer.labels if x.about == "creator"]
    return _split(sponsor), _split(creator)


# --- The run -------------------------------------------------------------------------------

NOT_WON = "Set the deal to Won first"
NOT_ON_CHANNEL = "This post is not on {name}'s channel"
TIKTOK_NOTE = "No transcript or comment sentiment for TikTok"
PROOF_DETECTOR = "proof"
COMMENTS_READ = 100


class ProofError(ValueError):
    """The proof run was refused or failed; nothing is stored."""


class ProofNotFound(ProofError):
    """An offer outside the organization, or a creator not included in it (404)."""


class ProofNotWon(ProofError):
    """The deal is not Won (409)."""


class ProofPostMissing(ProofError):
    """The platform has no such post: deleted, private or not a video (422)."""


class ProofUnavailable(ProofError):
    """The platform's key or token is not set (503)."""


class ProofDemoMiss(ProofError):
    """DEMO_MODE is on and the post's request is not in the cache (503)."""


class ProofFetchError(ProofError):
    """The platform did not answer (502)."""


@dataclass(frozen=True)
class ProofDeps:
    """`youtube` should be built with `refresh=True`: a proof reads the post's figures now.
    `audio.sources` gives the captions; `llm` checks the messages and labels the comments."""

    youtube: YouTubeClient | None
    tiktok_token: str | None
    http: httpx2.Client | None
    audio: AudioDeps
    llm: ModelClient | None


@dataclass
class _Fetched:
    post: IngestedPost
    on_channel: bool
    chunks: list[Chunk] = field(default_factory=list[Chunk])
    comments: list[str] | None = None  # None: not read (TikTok, or the request failed)
    notes: list[str] = field(default_factory=list[str])


def _handle(value: str | None) -> str:
    return (value or "").strip().lstrip("@").casefold()


def _fetch_youtube(target: PostUrl, deps: ProofDeps, channel_id: str | None) -> _Fetched:
    if deps.youtube is None:
        raise ProofUnavailable("YOUTUBE_API_KEY is not set")
    video_id = target.video_id
    assert video_id is not None  # parse_post_url always sets it for YouTube
    try:
        meta = deps.youtube.video(video_id)
    except CacheMissError as error:
        raise ProofDemoMiss(str(error)) from None
    except YouTubeError as error:
        raise ProofFetchError(str(error) or type(error).__name__) from None
    if meta is None:
        raise ProofPostMissing("Video not found or private")
    fetched = _Fetched(meta.post, on_channel=bool(channel_id) and meta.channel_id == channel_id)
    outcome = get_transcript(video_id, demo=False, sources=deps.audio.sources)
    if outcome.transcript is None:
        why = outcome.status.replace("_", " ")
        fetched.notes.append(f"No transcript ({why}): messages checked in the description only")
    else:
        fetched.chunks = chunk_transcript(outcome.transcript.lines)
    try:
        fetched.comments = [c.text for c in deps.youtube.top_comments(video_id, COMMENTS_READ)]
    except (YouTubeError, CacheMissError) as error:
        fetched.notes.append(f"Comments not read: {error}")
    return fetched


def _fetch_tiktok(target: PostUrl, deps: ProofDeps, handle: str | None) -> _Fetched:
    if not deps.tiktok_token:
        raise ProofUnavailable("APIFY_TOKEN is not set")
    try:
        # Fresh figures, except in DEMO_MODE, which only ever reads the cache.
        found = fetch_post(target.url, deps.tiktok_token, deps.http, refresh=not demo_mode())
    except CacheMissError as error:
        raise ProofDemoMiss(str(error)) from None
    except ApifyError as error:
        raise ProofFetchError(str(error) or type(error).__name__) from None
    if found is None:
        raise ProofPostMissing("TikTok post not found or private")
    owner = _handle(handle)
    return _Fetched(found.post, on_channel=bool(owner) and _handle(found.handle) == owner)


PROOF_UPSERT_SQL = """
INSERT INTO brand_exposures (creator_id, content_item_id, brand, category, exposure_type,
    evidence_url, matched_text, confidence, posted_at, detector, in_catalog)
VALUES (?, ?, ?, ?, 'paid_ad', ?, ?, 1.0, ?, ?, 1)
ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET
    category = excluded.category,
    evidence_url = excluded.evidence_url,
    matched_text = excluded.matched_text,
    confidence = excluded.confidence,
    posted_at = excluded.posted_at
"""


def _proof_text(offer: Offer) -> str:
    return f"Proof run for the {offer.brand} deal #{offer.id}"


def _drop_exposures(
    conn: sqlite3.Connection, creator_id: int, offer: Offer, keep: int | None
) -> None:
    """Removes the paid exposures an earlier proof run of this deal wrote for the creator, on
    any post but `keep` (its content item), so a re-check with another post leaves no exposure,
    and no competitor cooldown, for the first post. Runs in the caller's transaction."""
    conn.execute(
        "DELETE FROM brand_exposures WHERE creator_id = ? AND brand = ? AND detector = ?"
        " AND matched_text = ? AND (? IS NULL OR content_item_id != ?)",
        (creator_id, offer.brand, PROOF_DETECTOR, _proof_text(offer), keep, keep),
    )


def _write_exposure(
    conn: sqlite3.Connection, org_id: int, creator_id: int, post: IngestedPost, offer: Offer
) -> tuple[Exposure | None, str | None]:
    """Stores the post under the creator and writes one paid exposure for the deal's brand and
    category (detector `proof`, confidence 1.0). Returns the exposure as the ledger reads it,
    or a note when the post has no date (the ledger needs one)."""
    upsert_content_items(conn, creator_id, [post])
    row = conn.execute(
        "SELECT id, posted_at FROM content_items"
        " WHERE creator_id = ? AND platform = ? AND external_id = ?",
        (creator_id, post.platform, post.external_id),
    ).fetchone()
    if row["posted_at"] is None:
        _drop_exposures(conn, creator_id, offer, None)
        return None, "The post has no date: nothing written to the ledger"
    _drop_exposures(conn, creator_id, offer, row["id"])
    conn.execute(
        PROOF_UPSERT_SQL,
        (
            creator_id,
            row["id"],
            offer.brand,
            offer.category,
            post.url,
            _proof_text(offer),
            row["posted_at"],
            PROOF_DETECTOR,
        ),
    )
    exposure = conn.execute(
        EXPOSURE_SELECT
        + " WHERE c.org_id = ? AND b.content_item_id = ? AND b.brand = ? AND b.detector = ?",
        (org_id, row["id"], offer.brand, PROOF_DETECTOR),
    ).fetchone()
    return exposure_from_row(exposure, ""), None


def _store(conn: sqlite3.Connection, report: ProofReport) -> None:
    conn.execute(
        "INSERT INTO proof_reports (offer_id, creator_id, url, report_json, checked_at)"
        " VALUES (?, ?, ?, ?, ?) ON CONFLICT (offer_id, creator_id) DO UPDATE SET"
        " url = excluded.url, report_json = excluded.report_json,"
        " checked_at = excluded.checked_at",
        (
            report.offer_id,
            report.creator_id,
            report.url,
            report.model_dump_json(),
            report.checked_at.isoformat(),
        ),
    )


def _why(error: Exception) -> str:
    return str(error) or type(error).__name__


def run_proof(
    conn: sqlite3.Connection, org_id: int, request: ProofRequest, deps: ProofDeps, now: datetime
) -> ProofReport:
    """Checks one included creator's published post for a Won deal and stores the report (a
    second check replaces it). Raises `ProofNotFound` (unknown offer, or a creator not included
    after the saved edits), `ProofNotWon`, `UnsupportedUrlError` (Instagram or anything but one
    YouTube or TikTok video), `ProofPostMissing`, `ProofUnavailable` (no key or token),
    `ProofFetchError` (the platform failed) and `ProofDemoMiss` (DEMO_MODE, not cached). A failed
    model call is a note, not a failure: the platform's figures are still reported."""
    offer = offers.get_offer(conn, org_id, request.offer_id)
    if offer is None:
        raise ProofNotFound(f"Unknown offer: {request.offer_id}")
    if offer.status != "won":
        raise ProofNotWon(NOT_WON)
    creator = next(
        (
            c
            for c in offers.current_creators(offer)
            if c.included and c.creator_id == request.creator_id
        ),
        None,
    )
    if creator is None:
        raise ProofNotFound(f"Creator {request.creator_id} is not in this offer")
    target = parse_post_url(request.url)
    owner = conn.execute(
        "SELECT youtube_channel_id, tiktok_handle FROM creators WHERE id = ? AND org_id = ?",
        (creator.creator_id, org_id),
    ).fetchone()
    channel_id = owner["youtube_channel_id"] if owner else None
    handle = owner["tiktok_handle"] if owner else None
    if target.platform == "youtube":
        fetched = _fetch_youtube(target, deps, channel_id)
    else:
        fetched = _fetch_tiktok(target, deps, handle)
    post = fetched.post
    notes = list(fetched.notes)

    caption = post_text(post.title, post.caption, post.hashtags)
    spoken = " ".join(c.text for c in fetched.chunks)
    tracked = next(t for t in offers.tracking_of(offer) if t.creator_id == creator.creator_id)
    found = check_tracking("\n".join(p for p in (caption, spoken) if p), tracked.link, tracked.code)
    if tracked.link is None:
        notes.append("No landing page on the deal: only the promo code was looked for")

    try:
        messages = check_messages(
            offer.parsed_brief.mandatory_messages, fetched.chunks, caption, client=deps.llm
        )
    except (LlmError, CacheMissError) as error:
        messages = []
        notes.append(f"Message check failed: {_why(error)}")
    disclosed, term = check_disclosure(post)

    sponsor = creator_side = None
    if post.platform == "tiktok":
        notes.append(TIKTOK_NOTE)
    elif fetched.comments is not None:
        try:
            sponsor, creator_side = split_sentiment(fetched.comments, offer.brand, client=deps.llm)
        except (LlmError, CacheMissError) as error:
            notes.append(f"Comment check failed: {_why(error)}")

    exposure = None
    if fetched.on_channel:
        exposure, note = _write_exposure(conn, org_id, creator.creator_id, post, offer)
        if note:
            notes.append(note)
    else:
        _drop_exposures(conn, creator.creator_id, offer, None)
        notes.append(NOT_ON_CHANNEL.format(name=creator.name))

    # The deal page's own figure (#172): the median per post × the posts in the creator's package.
    projected_views = pricing.package_views(
        creator.median_views_10, pricing.package_posts(d.quantity for d in creator.deliverables)
    )
    report = ProofReport(
        offer_id=offer.id,
        creator_id=creator.creator_id,
        url=post.url,
        platform=post.platform,
        checked_at=now,
        views=post.views,
        likes=post.likes,
        comments=post.comments_count,
        projected_views=projected_views,
        price_eur=creator.price_eur,
        actual_cpm_eur=pricing.offer_cpm(creator.price_eur, post.views or 0),
        projected_cpm_eur=pricing.offer_cpm(creator.price_eur, projected_views),
        link_found=found.link_found,
        code_found=found.code_found,
        tracking_quote=found.quote,
        messages=messages,
        disclosure_found=disclosed,
        disclosure_term=term,
        sponsor_sentiment=sponsor,
        creator_sentiment=creator_side,
        new_exposure=exposure,
        notes=notes,
    )
    _store(conn, report)
    conn.commit()
    return report
