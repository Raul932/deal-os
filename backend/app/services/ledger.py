"""Writes Layer 1 detections to `brand_exposures`, the evidence ledger. Rerunnable: each run
upserts what it finds (row IDs stay stable) and removes the post's Layer 1 rows it no longer
finds, so a dictionary fix cleans the ledger on the next run."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import cast

import httpx2

from app.services.detection import (
    Brand,
    DisclosureTerm,
    detect_post,
    load_brand_terms,
    load_disclosure_terms,
    org_brands,
    post_text,
)
from app.services.media import download_cover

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
