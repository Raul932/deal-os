"""Layer 1: rule-based detection of paid brand collaborations in a post's text. Pure: no
database writes and no network. `ledger.py` stores what this finds."""

import csv
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from app.config import SEED_DIR

MatchMode = Literal["word", "case", "tag", "exclude"]
Strength = Literal["strong", "weak"]
DisclosureMatch = Literal["anywhere", "label"]

MATCH_MODES: frozenset[str] = frozenset({"word", "case", "tag", "exclude"})
STRENGTHS: frozenset[str] = frozenset({"strong", "weak"})
DISCLOSURE_MATCHES: frozenset[str] = frozenset({"anywhere", "label"})

BRAND_TERMS_PATH = SEED_DIR / "brand_terms.csv"
DISCLOSURE_TERMS_PATH = SEED_DIR / "disclosure_terms.csv"


@dataclass(frozen=True)
class BrandTerm:
    brand: str
    term: str
    match: MatchMode


@dataclass(frozen=True)
class Brand:
    name: str
    category: str
    terms: tuple[BrandTerm, ...]


@dataclass(frozen=True)
class DisclosureTerm:
    term: str
    strength: Strength
    match: DisclosureMatch


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        text = f.read().removeprefix("﻿")
    reader = csv.DictReader(text.splitlines())
    return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in reader]


def load_brand_terms(path: Path = BRAND_TERMS_PATH) -> list[BrandTerm]:
    """`brand,term,match,notes`. An unknown `match` raises `ValueError`."""
    terms: list[BrandTerm] = []
    for number, row in enumerate(_read_rows(path), start=1):
        if not row.get("brand") or not row.get("term"):
            continue
        match = row.get("match", "")
        if match not in MATCH_MODES:
            raise ValueError(f"{path.name} row {number}: unknown match {match!r}")
        terms.append(BrandTerm(row["brand"], row["term"], cast(MatchMode, match)))
    return terms


def load_disclosure_terms(path: Path = DISCLOSURE_TERMS_PATH) -> list[DisclosureTerm]:
    """The `channel = text` rows only: spoken terms are Layer 2, and the TikTok paid flag is
    read from `content_items.is_sponsored`."""
    terms: list[DisclosureTerm] = []
    for number, row in enumerate(_read_rows(path), start=1):
        if row.get("channel") != "text" or not row.get("term"):
            continue
        strength = row.get("strength", "")
        match = row.get("match") or "anywhere"
        if strength not in STRENGTHS or match not in DISCLOSURE_MATCHES:
            raise ValueError(f"{path.name} row {number}: bad strength or match")
        terms.append(
            DisclosureTerm(row["term"], cast(Strength, strength), cast(DisclosureMatch, match))
        )
    return terms


def org_brands(conn: sqlite3.Connection, org_id: int, terms: Sequence[BrandTerm]) -> list[Brand]:
    """One `Brand` per sponsor of the org. Its terms are the file rows for that brand
    (case-insensitive), or the brand name in `word` mode when the file has none, plus each
    catalog name variant in `word` mode."""
    by_brand: dict[str, list[BrandTerm]] = {}
    for term in terms:
        by_brand.setdefault(term.brand.casefold(), []).append(term)
    brands: list[Brand] = []
    rows = conn.execute(
        "SELECT brand, category, name_variants_json FROM sponsor_catalog"
        " WHERE org_id = ? ORDER BY brand",
        (org_id,),
    ).fetchall()
    for row in rows:
        name: str = row["brand"]
        own = [BrandTerm(name, t.term, t.match) for t in by_brand.get(name.casefold(), [])] or [
            BrandTerm(name, name, "word")
        ]
        variants = cast(list[str], json.loads(row["name_variants_json"] or "[]"))
        for variant in variants:
            extra = BrandTerm(name, variant, "word")
            if variant.strip() and extra not in own:
                own.append(extra)
        brands.append(Brand(name, row["category"], tuple(own)))
    return brands
