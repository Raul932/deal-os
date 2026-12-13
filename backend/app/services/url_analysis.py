"""The Live URL Analyzer's storage: roster lookup, the ledger writes for a roster creator's post,
and the stored `UrlAnalysis` (`url_analyses`). Detection itself lives in `detection.py` and the
per-post writers in `ledger.py`, shared with ingestion: nothing here detects."""

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx2
from chromadb import Collection
from pydantic import BaseModel

from app.models.schemas import (
    AdVerdict,
    AudioMention,
    TextDetection,
    TranscriptChunk,
    UrlAnalysis,
    VisualDetection,
)
from app.services.contact_sheet import ContactSheet
from app.services.content import IngestedPost, upsert_content_items
from app.services.creators import EXPOSURE_SELECT, exposure_from_row
from app.services.detection import (
    AudioHit,
    Brand,
    Detection,
    DisclosureTerm,
    VisualFinding,
    VisualResult,
)
from app.services.ledger import detect_text_post, write_audio_mentions, write_visual
from app.services.transcripts import Chunk, Transcript
from app.services.vectors import replace_chunks

log = logging.getLogger(__name__)


def find_roster_creator(
    conn: sqlite3.Connection,
    org_id: int,
    *,
    channel_id: str | None = None,
    tiktok_handle: str | None = None,
) -> int | None:
    """The org's roster creator who owns the YouTube channel or the TikTok handle (compared
    case-insensitively, without `@`). None when no roster creator of this org matches."""
    if channel_id:
        row = conn.execute(
            "SELECT id FROM creators WHERE org_id = ? AND is_roster = 1"
            " AND youtube_channel_id = ? ORDER BY id LIMIT 1",
            (org_id, channel_id),
        ).fetchone()
        if row is not None:
            return row["id"]
    handle = (tiktok_handle or "").strip().lstrip("@").casefold()
    if handle:
        rows = conn.execute(
            "SELECT id, tiktok_handle FROM creators WHERE org_id = ? AND is_roster = 1"
            " AND tiktok_handle IS NOT NULL ORDER BY id",
            (org_id,),
        ).fetchall()
        for row in rows:
            if str(row["tiktok_handle"]).strip().lstrip("@").casefold() == handle:
                return row["id"]
    return None


class Poster(BaseModel):
    """Who posted an analyzed video, stored with the analysis (#199): what turning the
    analysis into Radar opportunities needs to make the poster a watchlist creator."""

    name: str
    channel_id: str | None = None  # YouTube
    handle: str | None = None  # TikTok: lower case, no `@`
    post: IngestedPost


@dataclass
class Findings:
    """What one analyzer run found for one post, before anything is stored."""

    post: IngestedPost
    transcript: Transcript | None = None
    chunks: list[Chunk] = field(default_factory=list[Chunk])
    text: list[Detection] = field(default_factory=list[Detection])
    audio: list[AudioHit] = field(default_factory=list[AudioHit])
    sheet: ContactSheet | None = None
    visual: VisualResult | None = None
    visual_findings: list[VisualFinding] = field(default_factory=list[VisualFinding])


def write_roster_post(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    findings: Findings,
    brands: Sequence[Brand],
    disclosures: Sequence[DisclosureTerm],
    collection: Collection | None,
    http: httpx2.Client | None,
) -> int:
    """Stores the post under the roster creator and writes its ledger rows with the same
    per-post writers as ingestion. A post with no date writes no ledger rows (writing would
    prune the post's rows). Commits; returns the `content_items` id."""
    post = findings.post
    upsert_content_items(conn, creator_id, [post])
    row = conn.execute(
        "SELECT * FROM content_items WHERE creator_id = ? AND platform = ? AND external_id = ?",
        (creator_id, post.platform, post.external_id),
    ).fetchone()
    item_id: int = row["id"]
    if row["posted_at"] is None:
        return item_id
    detect_text_post(conn, creator_id, row, brands, disclosures, http)
    if findings.transcript is not None:
        if collection is not None:
            try:
                replace_chunks(
                    collection,
                    org_id=org_id,
                    creator_id=creator_id,
                    content_item_id=item_id,
                    transcript=findings.transcript,
                    chunks=findings.chunks,
                )
            except Exception as error:  # storage is a side output: the ledger rows still go in
                log.warning("%s: chunks not stored: %s", post.external_id, error)
        write_audio_mentions(conn, creator_id, row, findings.audio)
    if findings.sheet is not None and findings.visual is not None:
        conn.execute(
            "UPDATE content_items SET contact_sheet_path = ? WHERE id = ?",
            (findings.sheet.sheet, item_id),
        )
        write_visual(conn, creator_id, row, findings.visual)
    conn.commit()
    return item_id


def _analysis(
    conn: sqlite3.Connection,
    analysis_id: int,
    org_id: int,
    url: str,
    findings: Findings,
    content_item_id: int | None,
    media_base: str,
    ad: AdVerdict | None,
    on_roster: bool,
) -> UrlAnalysis:
    post = findings.post
    exposures = []
    if content_item_id is not None:
        rows = conn.execute(
            EXPOSURE_SELECT
            + " WHERE c.org_id = ? AND b.content_item_id = ? ORDER BY b.timestamp_sec, b.id",
            (org_id, content_item_id),
        ).fetchall()
        exposures = [exposure_from_row(r, media_base) for r in rows]
    return UrlAnalysis(
        id=analysis_id,
        url=url,
        platform=post.platform,
        title=post.title or post.caption,
        transcript=[TranscriptChunk(start_sec=c.start_sec, text=c.text) for c in findings.chunks],
        contact_sheet_url=media_base + findings.sheet.sheet if findings.sheet else None,
        audio_mentions=[
            AudioMention(
                brand=h.brand,
                is_sponsored=h.is_sponsored,
                quote=h.quote,
                timestamp_sec=h.timestamp_sec,
                confidence=h.confidence,
            )
            for h in findings.audio
        ],
        visual_detections=[
            VisualDetection(
                brand=f.brand,
                tile_index=f.tile_index,
                kind=f.kind,
                description=f.description,
                confidence=f.confidence,
            )
            for f in findings.visual_findings
        ],
        text_detections=[
            TextDetection(
                brand=d.brand,
                category=d.category,
                matched_text=d.matched_text,
                confidence=d.confidence,
            )
            for d in findings.text
        ],
        exposures=exposures,
        ad=ad,
        on_roster=on_roster,
    )


def save_analysis(
    conn: sqlite3.Connection,
    org_id: int,
    url: str,
    findings: Findings,
    creator_id: int | None,
    content_item_id: int | None,
    media_base: str,
    *,
    ad: AdVerdict | None = None,
    on_roster: bool = False,
    poster: Poster | None = None,
) -> UrlAnalysis:
    """Stores the run's `UrlAnalysis` and returns it; its id is the `url_analyses` row id.
    `exposures` are the post's ledger rows when it belongs to a roster creator, else empty.
    `ad` is the ad check's verdict (None when it failed)."""
    cursor = conn.execute(
        "INSERT INTO url_analyses (org_id, url, platform, external_id, creator_id, result_json,"
        " created_at, poster_json) VALUES (?, ?, ?, ?, ?, '{}', ?, ?)",
        (
            org_id,
            url,
            findings.post.platform,
            findings.post.external_id,
            creator_id,
            datetime.now(UTC).isoformat(timespec="seconds"),
            poster.model_dump_json() if poster else None,
        ),
    )
    analysis_id = cursor.lastrowid
    assert analysis_id is not None
    result = _analysis(
        conn, analysis_id, org_id, url, findings, content_item_id, media_base, ad, on_roster
    )
    conn.execute(
        "UPDATE url_analyses SET result_json = ? WHERE id = ?",
        (result.model_dump_json(), analysis_id),
    )
    conn.commit()
    return result


def load_analysis(conn: sqlite3.Connection, analysis_id: int) -> UrlAnalysis | None:
    row = conn.execute(
        "SELECT result_json FROM url_analyses WHERE id = ?", (analysis_id,)
    ).fetchone()
    return UrlAnalysis.model_validate_json(row["result_json"]) if row else None


def load_poster(conn: sqlite3.Connection, analysis_id: int) -> Poster | None:
    """Who posted the analyzed video; None for an unknown id or an analysis saved before
    #199 stored posters."""
    row = conn.execute(
        "SELECT poster_json FROM url_analyses WHERE id = ?", (analysis_id,)
    ).fetchone()
    return Poster.model_validate_json(row["poster_json"]) if row and row["poster_json"] else None
