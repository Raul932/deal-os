"""Writes detections to `brand_exposures`, the evidence ledger: Layer 1 (`layer1_text`, a
post's text) and Layer 2 (`layer2_audio`, a YouTube video's speech). Rerunnable: each run
upserts what it finds (row IDs stay stable) and removes the post's rows of the same detector it
no longer finds, so a dictionary fix cleans the ledger on the next run. A detector never
touches another detector's rows."""

import json
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import cast

import httpx2
from chromadb import Collection

from app.config import load_env
from app.services.cache import CacheMissError
from app.services.detection import (
    AudioHit,
    Brand,
    DisclosureTerm,
    best_per_brand,
    detect_post,
    load_brand_terms,
    load_disclosure_terms,
    match_chunks,
    org_brands,
    post_text,
    speech_brands,
    verify_audio,
)
from app.services.llm import LlmError, ModelClient
from app.services.media import evidence_image
from app.services.transcripts import (
    TranscriptSources,
    chunk_transcript,
    download_audio,
    get_transcript,
    load_demo_creators,
    youtube_captions,
)
from app.services.vectors import replace_chunks, transcripts_collection

DETECTOR = "layer1_text"

UPSERT_SQL = """
INSERT INTO brand_exposures (creator_id, content_item_id, brand, category, exposure_type,
    evidence_url, evidence_frame_path, matched_text, confidence, posted_at, detector)
VALUES (?, ?, ?, ?, 'paid_ad', ?, ?, ?, ?, ?, ?)
ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET
    category = excluded.category,
    matched_text = excluded.matched_text,
    confidence = excluded.confidence,
    posted_at = excluded.posted_at,
    evidence_url = excluded.evidence_url,
    evidence_frame_path = COALESCE(excluded.evidence_frame_path,
                                   brand_exposures.evidence_frame_path)
RETURNING evidence_frame_path
"""


@dataclass
class PaidRow:
    creator: str
    brand: str
    platform: str
    posted_at: str
    url: str
    matched_text: str
    cover: str | None


@dataclass
class DetectReport:
    creator: str
    scanned: int = 0
    written: int = 0
    removed: int = 0
    paid: list[PaidRow] = field(default_factory=list[PaidRow])
    brand_unknown: list[str] = field(default_factory=list[str])
    undated: list[str] = field(default_factory=list[str])
    covers_missing: list[str] = field(default_factory=list[str])


def _prune(
    conn: sqlite3.Connection, content_item_id: int, keep: Sequence[str], detector: str = DETECTOR
) -> int:
    marks = ", ".join("?" for _ in keep)
    sql = "DELETE FROM brand_exposures WHERE content_item_id = ? AND detector = ?"
    if keep:
        sql += f" AND brand NOT IN ({marks})"
    return conn.execute(sql, (content_item_id, detector, *keep)).rowcount


def detect_creator(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    *,
    brands: Sequence[Brand] | None = None,
    disclosures: Sequence[DisclosureTerm] | None = None,
    http: httpx2.Client | None = None,
) -> DetectReport:
    """Runs Layer 1 over every stored post of one creator of the org and updates the ledger.
    Raises `ValueError` when the creator is not in the org."""
    creator = conn.execute(
        "SELECT id, name FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if creator is None:
        raise ValueError(f"creator {creator_id} is not in organization {org_id}")
    if brands is None:
        brands = org_brands(conn, org_id, load_brand_terms())
    if disclosures is None:
        disclosures = load_disclosure_terms()

    report = DetectReport(creator=creator["name"])
    posts = conn.execute(
        "SELECT * FROM content_items WHERE creator_id = ? ORDER BY posted_at DESC, id",
        (creator_id,),
    ).fetchall()
    for post in posts:
        report.scanned += 1
        hashtags = cast(list[str], json.loads(post["hashtags_json"] or "[]"))
        text = post_text(post["title"], post["caption"], hashtags)
        found = detect_post(
            text, bool(post["is_sponsored"]), brands, disclosures, post["platform"]
        )
        if not found and post["is_sponsored"]:
            report.brand_unknown.append(post["url"])
        if found and post["posted_at"] is None:
            report.undated.append(post["url"])
            found = []
        cover = None
        if found:
            cover = evidence_image(
                post["platform"], post["external_id"], post["cover_image_url"], http
            )
        stored_cover: str | None = None
        for d in found:
            row = conn.execute(
                UPSERT_SQL,
                (
                    creator_id,
                    post["id"],
                    d.brand,
                    d.category,
                    post["url"],
                    cover,
                    d.matched_text,
                    d.confidence,
                    post["posted_at"],
                    DETECTOR,
                ),
            ).fetchone()
            stored_cover = row["evidence_frame_path"]
            report.written += 1
            report.paid.append(
                PaidRow(
                    creator=creator["name"],
                    brand=d.brand,
                    platform=post["platform"],
                    posted_at=post["posted_at"],
                    url=post["url"],
                    matched_text=d.matched_text,
                    cover=stored_cover,
                )
            )
        if found and post["platform"] == "tiktok" and stored_cover is None:
            report.covers_missing.append(post["url"])
        report.removed += _prune(conn, post["id"], [d.brand for d in found])
        conn.commit()  # no write lock is held while the next cover downloads
    conn.commit()
    return report


def redetect_org(
    conn: sqlite3.Connection, org_id: int, *, http: httpx2.Client | None = None
) -> list[DetectReport]:
    """Reruns Layer 1 for every creator of the org, after its catalog changed: a new sponsor's
    old posts enter the ledger, a renamed or deleted one's leave it. Rows written by other
    detectors are never touched."""
    brands = org_brands(conn, org_id, load_brand_terms())
    disclosures = load_disclosure_terms()
    creators = conn.execute("SELECT id FROM creators WHERE org_id = ? ORDER BY id", (org_id,))
    return [
        detect_creator(conn, org_id, c["id"], brands=brands, disclosures=disclosures, http=http)
        for c in creators.fetchall()
    ]


# --- Layer 2: audio ----------------------------------------------------------------------

AUDIO_DETECTOR = "layer2_audio"

AUDIO_UPSERT_SQL = """
INSERT INTO brand_exposures (creator_id, content_item_id, brand, category, exposure_type,
    timestamp_sec, evidence_url, matched_text, confidence, posted_at, detector)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET
    category = excluded.category,
    exposure_type = excluded.exposure_type,
    timestamp_sec = excluded.timestamp_sec,
    matched_text = excluded.matched_text,
    confidence = excluded.confidence,
    posted_at = excluded.posted_at,
    evidence_url = excluded.evidence_url
"""


def evidence_link(video_id: str, second: int) -> str:
    """The video, opened at the second the brand is said."""
    return f"https://www.youtube.com/watch?v={video_id}&t={second}s"


def _audio_exposure(hit: AudioHit) -> tuple[str, str]:
    """A spoken sponsorship is a paid signal (Hard Block and cooldown); a plain mention is a
    Soft Warning."""
    if hit.is_sponsored:
        return "paid_ad", f'"{hit.quote}" [spoken sponsorship]'
    return "audio_mention", f'"{hit.quote}" [spoken mention]'


def write_audio_mentions(
    conn: sqlite3.Connection, creator_id: int, post: sqlite3.Row, hits: Sequence[AudioHit]
) -> tuple[int, int]:
    """Upserts one row per brand of the video and removes its audio rows for other brands.
    Returns (written, removed)."""
    for hit in hits:
        exposure_type, matched_text = _audio_exposure(hit)
        conn.execute(
            AUDIO_UPSERT_SQL,
            (
                creator_id,
                post["id"],
                hit.brand,
                hit.category,
                exposure_type,
                hit.timestamp_sec,
                evidence_link(post["external_id"], hit.timestamp_sec),
                matched_text,
                hit.confidence,
                post["posted_at"],
                AUDIO_DETECTOR,
            ),
        )
    removed = _prune(conn, post["id"], [h.brand for h in hits], AUDIO_DETECTOR)
    return len(hits), removed


@dataclass(frozen=True)
class AudioDeps:
    sources: TranscriptSources
    collection: Collection | None
    client: ModelClient | None = None


def default_audio_deps() -> AudioDeps:
    """The real sources: YouTube captions, yt-dlp, Groq, Chroma on disk, Gemini."""
    load_env()
    sources = TranscriptSources(
        fetcher=youtube_captions,
        downloader=download_audio,
        http=httpx2.Client(timeout=120),
        groq_key=os.environ.get("GROQ_API_KEY") or None,
    )
    return AudioDeps(sources=sources, collection=transcripts_collection())


@dataclass
class AudioRow:
    creator: str
    brand: str
    exposure_type: str
    quote: str
    timestamp_sec: int
    url: str


@dataclass
class AudioReport:
    creator: str
    videos: int = 0
    captions: int = 0
    whisper: int = 0
    no_captions: int = 0
    blocked: int = 0
    errors: int = 0
    skipped_no_date: int = 0
    chunks: int = 0
    candidates: int = 0
    written: int = 0
    removed: int = 0
    dropped: int = 0
    notes: list[str] = field(default_factory=list[str])
    mentions: list[AudioRow] = field(default_factory=list[AudioRow])


def _detect_audio_video(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    creator_name: str,
    post: sqlite3.Row,
    deps: AudioDeps,
    brands: Sequence[Brand],
    spoken: Sequence[Brand],
    is_demo: bool,
    refresh: bool,
    report: AudioReport,
) -> None:
    video_id: str = post["external_id"]
    outcome = get_transcript(video_id, demo=is_demo, sources=deps.sources, refresh=refresh)
    if outcome.status == "no_captions":
        report.no_captions += 1
    elif outcome.status == "blocked":
        report.blocked += 1
    elif outcome.status == "captions":
        report.captions += 1
    elif outcome.status == "whisper":
        report.whisper += 1
    elif outcome.status == "error":
        report.errors += 1
    if outcome.transcript is None:
        if outcome.note:
            report.notes.append(f"{video_id}: {outcome.status}: {outcome.note}")
        return
    chunks = chunk_transcript(outcome.transcript.lines)
    report.chunks += len(chunks)
    if deps.collection is not None:
        try:
            replace_chunks(
                deps.collection,
                org_id=org_id,
                creator_id=creator_id,
                content_item_id=post["id"],
                transcript=outcome.transcript,
                chunks=chunks,
            )
        except Exception as error:  # storage is a side output: Layer 2 still runs
            report.notes.append(f"{video_id}: chunks not stored: {error}")
    candidates = match_chunks(chunks, spoken)
    report.candidates += len(candidates)
    try:
        hits, dropped = verify_audio(post["title"], candidates, brands, client=deps.client)
    except (LlmError, CacheMissError) as error:
        report.notes.append(f"{video_id}: model not asked: {error}")
        return
    report.dropped += dropped
    best = best_per_brand(hits)
    if best and post["posted_at"] is None:
        # Writing would prune this video's earlier rows: skip it and keep them.
        report.skipped_no_date += 1
        report.notes.append(f"{video_id}: no post date, mentions not written, rows kept")
        return
    written, removed = write_audio_mentions(conn, creator_id, post, best)
    report.written += written
    report.removed += removed
    for hit in best:
        exposure_type, _ = _audio_exposure(hit)
        report.mentions.append(
            AudioRow(
                creator=creator_name,
                brand=hit.brand,
                exposure_type=exposure_type,
                quote=hit.quote,
                timestamp_sec=hit.timestamp_sec,
                url=evidence_link(video_id, hit.timestamp_sec),
            )
        )
    conn.commit()


def detect_audio_creator(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    deps: AudioDeps,
    *,
    brands: Sequence[Brand] | None = None,
    demo: frozenset[str] | None = None,
    refresh: bool = False,
) -> AudioReport:
    """Transcripts and Layer 2 over every YouTube video of one creator of the org. A video
    whose transcript or model answer is missing keeps its ledger rows. Raises `ValueError` when
    the creator is not in the org."""
    creator = conn.execute(
        "SELECT id, name FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if creator is None:
        raise ValueError(f"creator {creator_id} is not in organization {org_id}")
    if brands is None:
        brands = org_brands(conn, org_id, load_brand_terms())
    spoken = speech_brands(brands)
    if demo is None:
        demo = load_demo_creators()
    is_demo = str(creator["name"]).strip().casefold() in demo

    report = AudioReport(creator=creator["name"])
    posts = conn.execute(
        "SELECT * FROM content_items WHERE creator_id = ? AND platform = 'youtube'"
        " ORDER BY posted_at DESC, id",
        (creator_id,),
    ).fetchall()
    for post in posts:
        report.videos += 1
        try:
            _detect_audio_video(
                conn,
                org_id,
                creator_id,
                creator["name"],
                post,
                deps,
                brands,
                spoken,
                is_demo,
                refresh,
                report,
            )
        except Exception as error:  # one bad video must not stop the run
            conn.rollback()
            report.errors += 1
            report.notes.append(f"{post['external_id']}: error: {type(error).__name__}: {error}")
    conn.commit()
    return report
