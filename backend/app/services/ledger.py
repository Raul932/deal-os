"""Writes Layer 1 (text) and Layer 3 (visual) detections to `brand_exposures`, the evidence
ledger. Rerunnable: each run
upserts what it finds (row IDs stay stable) and removes the post's Layer 1 rows it no longer
finds, so a dictionary fix cleans the ledger on the next run."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import cast

import httpx2

from app.config import data_dir
from app.services.cache import CacheMissError
from app.services.contact_sheet import (
    ContactSheet,
    load_contact_sheet,
    make_contact_sheet,
    tile_label,
)
from app.services.detection import (
    Brand,
    DisclosureTerm,
    VisualFindings,
    VisualOverride,
    detect_post,
    load_brand_terms,
    load_disclosure_terms,
    load_visual_overrides,
    org_brands,
    post_text,
    visual_exposures,
)
from app.services.llm import LlmError, VisionClient, call_vision_llm
from app.services.media import MediaToolError, Runner, download_cover, download_video, run_tool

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


def _prune(conn: sqlite3.Connection, content_item_id: int, keep: Sequence[str]) -> int:
    marks = ", ".join("?" for _ in keep)
    sql = "DELETE FROM brand_exposures WHERE content_item_id = ? AND detector = ?"
    if keep:
        sql += f" AND brand NOT IN ({marks})"
    return conn.execute(sql, (content_item_id, DETECTOR, *keep)).rowcount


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
        found = detect_post(text, bool(post["is_sponsored"]), brands, disclosures)
        if not found and post["is_sponsored"]:
            report.brand_unknown.append(post["url"])
        if found and post["posted_at"] is None:
            report.undated.append(post["url"])
            found = []
        cover = None
        if found and post["platform"] == "tiktok":
            cover = download_cover(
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


# --- Layer 3, visual -----------------------------------------------------------------------

VISUAL_DETECTOR = "layer3_visual"
VISUAL_PROMPT = "contact_sheet_vision"

VISUAL_UPSERT_SQL = """
INSERT INTO brand_exposures (creator_id, content_item_id, brand, category, exposure_type,
    evidence_url, evidence_frame_path, matched_text, confidence, timestamp_sec, posted_at,
    detector)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET
    category = excluded.category,
    exposure_type = excluded.exposure_type,
    matched_text = excluded.matched_text,
    confidence = excluded.confidence,
    timestamp_sec = excluded.timestamp_sec,
    evidence_frame_path = excluded.evidence_frame_path,
    evidence_url = excluded.evidence_url,
    posted_at = excluded.posted_at
"""


@dataclass
class VisualRow:
    creator: str
    brand: str
    exposure_type: str
    confidence: float
    posted_at: str
    url: str
    timestamp_sec: int
    frame: str
    matched_text: str


@dataclass
class VisualReport:
    creator: str
    scanned: int = 0
    sheets: int = 0
    written: int = 0
    removed: int = 0
    rows: list[VisualRow] = field(default_factory=list[VisualRow])
    unknown: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    failed: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])


def _visual_user(external_id: str, times: Sequence[float]) -> str:
    stamps = ", ".join(tile_label(t) for t in times)
    return f"TikTok post {external_id}. Tile timestamps: {stamps}"


def _sheet_for(post: sqlite3.Row, run: Runner) -> ContactSheet | str:
    """The post's finished contact sheet, made if needed, or the reason it can't be."""
    external_id: str = post["external_id"]
    sheet = load_contact_sheet(external_id)
    if sheet is not None:
        return sheet
    video = download_video(external_id, post["url"], run)
    if video is None:
        return "video download failed"
    try:
        return make_contact_sheet(video, external_id, run)
    except MediaToolError as error:
        return str(error)


def _prune_visual(conn: sqlite3.Connection, content_item_id: int, keep: Sequence[str]) -> int:
    sql = "DELETE FROM brand_exposures WHERE content_item_id = ? AND detector = ?"
    if keep:
        sql += f" AND brand NOT IN ({', '.join('?' for _ in keep)})"
    return conn.execute(sql, (content_item_id, VISUAL_DETECTOR, *keep)).rowcount


def detect_visual_creator(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    *,
    brands: Sequence[Brand] | None = None,
    overrides: Sequence[VisualOverride] | None = None,
    client: VisionClient | None = None,
    run: Runner = run_tool,
    refresh: bool = False,
) -> VisualReport:
    """Runs Layer 3 over every dated TikTok post of one creator of the org: contact sheet
    (made once, reused after), one vision call per sheet, then upserts this post's
    `layer3_visual` rows and prunes the ones no longer seen. A post that fails is reported
    and its rows are left as they were. Raises `ValueError` when the creator is not in the
    org."""
    creator = conn.execute(
        "SELECT id, name FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if creator is None:
        raise ValueError(f"creator {creator_id} is not in organization {org_id}")
    if brands is None:
        brands = org_brands(conn, org_id, load_brand_terms())
    if overrides is None:
        overrides = load_visual_overrides()

    report = VisualReport(creator=creator["name"])
    posts = conn.execute(
        "SELECT * FROM content_items WHERE creator_id = ? AND platform = 'tiktok'"
        " AND posted_at IS NOT NULL ORDER BY posted_at DESC, id",
        (creator_id,),
    ).fetchall()
    for post in posts:
        report.scanned += 1
        url: str = post["url"]
        sheet = _sheet_for(post, run)
        if isinstance(sheet, str):
            report.failed.append((url, sheet))
            continue
        report.sheets += 1
        conn.execute(
            "UPDATE content_items SET contact_sheet_path = ? WHERE id = ?",
            (sheet.sheet, post["id"]),
        )
        conn.commit()
        try:
            image = (data_dir() / sheet.sheet).read_bytes()
            findings = call_vision_llm(
                VISUAL_PROMPT,
                _visual_user(post["external_id"], sheet.times),
                [image],
                VisualFindings,
                client=client,
                refresh=refresh,
            )
        except (LlmError, CacheMissError, OSError) as error:
            report.failed.append((url, str(error)))
            continue
        paid = [
            r["brand"]
            for r in conn.execute(
                "SELECT brand FROM brand_exposures WHERE content_item_id = ? AND detector = ?",
                (post["id"], DETECTOR),
            )
        ]
        result = visual_exposures(
            findings.items,
            brands,
            sheet.times,
            sheet.frames,
            external_id=post["external_id"],
            paid_brands=paid,
            overrides=overrides,
        )
        report.unknown.extend((url, name) for name in result.unknown)
        for e in result.exposures:
            conn.execute(
                VISUAL_UPSERT_SQL,
                (
                    creator_id,
                    post["id"],
                    e.brand,
                    e.category,
                    e.exposure_type,
                    url,
                    e.frame_path,
                    e.matched_text,
                    e.confidence,
                    e.timestamp_sec,
                    post["posted_at"],
                    VISUAL_DETECTOR,
                ),
            )
            report.written += 1
            report.rows.append(
                VisualRow(
                    creator=creator["name"],
                    brand=e.brand,
                    exposure_type=e.exposure_type,
                    confidence=e.confidence,
                    posted_at=post["posted_at"],
                    url=url,
                    timestamp_sec=e.timestamp_sec,
                    frame=e.frame_path,
                    matched_text=e.matched_text,
                )
            )
        report.removed += _prune_visual(conn, post["id"], [e.brand for e in result.exposures])
        conn.commit()
    return report
