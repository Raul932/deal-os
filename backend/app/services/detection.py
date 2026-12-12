"""Layer 1: rule-based detection of paid brand collaborations in a post's text. Layer 3: the
mapping of contact-sheet sightings to ledger rows. Pure: no database writes and no network.
`ledger.py` stores what this finds."""

import csv
import json
import re
import sqlite3
import unicodedata
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, Field

from app.config import SEED_DIR
from app.models.schemas import VisualDetection
from app.services.contact_sheet import tile_label

MatchMode = Literal["word", "case", "tag", "exclude"]
Strength = Literal["strong", "weak"]
DisclosureMatch = Literal["anywhere", "label"]

MATCH_MODES: frozenset[str] = frozenset({"word", "case", "tag", "exclude"})
STRENGTHS: frozenset[str] = frozenset({"strong", "weak"})
DISCLOSURE_MATCHES: frozenset[str] = frozenset({"anywhere", "label"})

BRAND_TERMS_PATH = SEED_DIR / "brand_terms.csv"
DISCLOSURE_TERMS_PATH = SEED_DIR / "disclosure_terms.csv"

CONFIDENCE: dict[str, float] = {"platform": 0.95, "strong": 0.9, "weak": 0.6}
PLATFORM_SIGNAL = "TikTok paid partnership"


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


# --- Matching ----------------------------------------------------------------------------

# "Not a letter or digit" on either side. `_` counts as a boundary, so `@glovo_ro` names Glovo.
_BEFORE = r"(?<![^\W_])"
_AFTER = r"(?![^\W_])"
_ALNUM = re.compile(r"[^\W_]")


def _fold_char(char: str, keep_case: bool) -> str:
    base = unicodedata.normalize("NFKD", char)[0]
    if not keep_case:
        lower = base.lower()
        if len(lower) == 1:
            return lower
    return base


def fold(text: str, *, keep_case: bool = False) -> str:
    """Strips diacritics (`ș`, `ş` → `s`) and lower-cases, one character for one character,
    so a match in the folded text is a span of the original text."""
    return "".join(_fold_char(c, keep_case) for c in text)


def post_text(title: str | None, caption: str | None, hashtags: Sequence[str]) -> str:
    """Title, caption and the hashtags as `#name` on one line, joined by newlines."""
    tags = " ".join(f"#{h.lstrip('#')}" for h in hashtags if h.strip("# "))
    return "\n".join(part for part in (title, caption, tags) if part and part.strip())


# A decomposed diacritic (`a` + U+0306) leaves its combining mark in the folded text.
_MARKS = "[\u0300-\u036f]*"


def _pattern(term: str, keep_case: bool) -> str:
    parts = fold(term, keep_case=keep_case).split()
    return r"\s+".join(_MARKS.join(re.escape(c) for c in part) for part in parts)


def _spans(term: str, match: str, folded: str, folded_case: str) -> Iterator[tuple[int, int]]:
    if match == "case":
        regex, haystack = _BEFORE + _pattern(term, True) + _AFTER, folded_case
    elif match == "tag":
        regex, haystack = r"(?<=[#@])" + _pattern(term.lstrip("#@"), False) + _AFTER, folded
    else:
        regex, haystack = _BEFORE + _pattern(term, False) + _AFTER, folded
    for found in re.finditer(regex, haystack):
        yield found.start(), found.end()


@dataclass(frozen=True)
class BrandHit:
    brand: str
    start: int
    end: int


def find_brand_hits(text: str, brands: Sequence[Brand]) -> list[BrandHit]:
    """Every brand mention, sorted by start. A hit inside one of its own brand's `exclude`
    phrases is dropped, and so is a hit inside a longer hit of another brand."""
    folded, folded_case = fold(text), fold(text, keep_case=True)
    hits: set[BrandHit] = set()
    for brand in brands:
        excluded = [
            span
            for t in brand.terms
            if t.match == "exclude"
            for span in _spans(t.term, "word", folded, folded_case)
        ]
        for t in brand.terms:
            if t.match == "exclude":
                continue
            for start, end in _spans(t.term, t.match, folded, folded_case):
                if not any(s <= start and end <= e for s, e in excluded):
                    hits.add(BrandHit(brand.name, start, end))
    kept = [
        h
        for h in hits
        if not any(
            o.brand != h.brand
            and o.start <= h.start
            and h.end <= o.end
            and o.end - o.start > h.end - h.start
            for o in hits
        )
    ]
    return sorted(kept, key=lambda h: (h.start, h.end, h.brand))


@dataclass(frozen=True)
class DisclosureHit:
    term: DisclosureTerm
    start: int
    end: int


def _is_label(text: str, start: int, end: int) -> bool:
    """Alone on its line (punctuation and emoji aside), or the first words of the post."""
    if not _ALNUM.search(text[:start]):
        return True
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    return not _ALNUM.search(text[line_start:start] + text[end:line_end])


def find_disclosures(text: str, terms: Sequence[DisclosureTerm]) -> list[DisclosureHit]:
    folded = fold(text)
    hits: list[DisclosureHit] = []
    for term in terms:
        for start, end in _spans(term.term, "word", folded, folded):
            if term.match == "anywhere" or _is_label(text, start, end):
                hits.append(DisclosureHit(term, start, end))
    return sorted(hits, key=lambda h: (h.start, h.end))


@dataclass(frozen=True)
class Detection:
    brand: str
    category: str
    confidence: float
    matched_text: str


def snippet(text: str, start: int, end: int, signal: str, width: int = 60) -> str:
    """The original text around a hit, whitespace collapsed, with the signal in brackets."""
    lo, hi = max(0, start - width), min(len(text), end + width)
    body = " ".join(text[lo:hi].split())
    return f"{'…' if lo > 0 else ''}{body}{'…' if hi < len(text) else ''} [{signal}]"


def _line(text: str, index: int) -> int:
    return text.count("\n", 0, index)


def detect_post(
    text: str,
    is_sponsored: bool,
    brands: Sequence[Brand],
    disclosures: Sequence[DisclosureTerm],
) -> list[Detection]:
    """One detection per brand that is named together with a paid signal (Design 5): a
    strong term anywhere (0.9), the TikTok paid flag (0.95), or a weak term on the brand's
    line (0.6). The highest signal wins. A brand with no signal gives nothing."""
    categories = {b.name: b.category for b in brands}
    found = find_disclosures(text, disclosures)
    strong = [d for d in found if d.term.strength == "strong"]
    weak = [d for d in found if d.term.strength == "weak"]
    best: dict[str, tuple[float, BrandHit, str]] = {}
    for hit in find_brand_hits(text, brands):
        signals: list[tuple[float, str]] = []
        if is_sponsored:
            signals.append((CONFIDENCE["platform"], PLATFORM_SIGNAL))
        if strong:
            signals.append((CONFIDENCE["strong"], text[strong[0].start : strong[0].end]))
        same_line = [w for w in weak if _line(text, w.start) == _line(text, hit.start)]
        if same_line:
            w = same_line[0]
            signals.append((CONFIDENCE["weak"], text[w.start : w.end]))
        if not signals:
            continue
        confidence, signal = max(signals, key=lambda s: s[0])
        current = best.get(hit.brand)
        if current is None or confidence > current[0]:
            best[hit.brand] = (confidence, hit, signal)
    ordered = sorted(best.items(), key=lambda item: item[1][1].start)
    return [
        Detection(brand, categories[brand], conf, snippet(text, hit.start, hit.end, signal))
        for brand, (conf, hit, signal) in ordered
    ]


# --- Layer 3, visual -----------------------------------------------------------------------

RiskCategory = Literal[
    "alcohol", "gambling", "tobacco", "crypto", "explicit", "dangerous_driving", "other"
]
OverrideAction = Literal["drop", "rename"]

MIN_VISUAL_CONFIDENCE = 0.5
VISUAL_OVERRIDES_PATH = SEED_DIR / "visual_overrides.csv"


class VisualFinding(VisualDetection):
    """The LLM schema for one sighting: `VisualDetection` with bounds and a risk category."""

    tile_index: int = Field(ge=0, le=8)
    confidence: float = Field(ge=0, le=1)
    risk_category: RiskCategory | None = None


class VisualFindings(BaseModel):
    items: list[VisualFinding]


@dataclass(frozen=True)
class VisualOverride:
    """A hand-check fix from `seed/visual_overrides.csv`, applied on every run."""

    external_id: str
    brand: str
    action: OverrideAction
    new_brand: str


def load_visual_overrides(path: Path = VISUAL_OVERRIDES_PATH) -> list[VisualOverride]:
    """`external_id,brand,action,new_brand,notes`. A missing file is no overrides; an unknown
    action, or a rename with no new brand, raises `ValueError`."""
    if not path.is_file():
        return []
    overrides: list[VisualOverride] = []
    for number, row in enumerate(_read_rows(path), start=1):
        if not row.get("external_id"):
            continue
        action = row.get("action", "")
        new_brand = row.get("new_brand", "")
        if action not in ("drop", "rename") or (action == "rename" and not new_brand):
            raise ValueError(f"{path.name} row {number}: bad action {action!r}")
        overrides.append(
            VisualOverride(row["external_id"], row.get("brand", ""), action, new_brand)
        )
    return overrides


def _same(a: str, b: str) -> bool:
    return " ".join(fold(a).split()) == " ".join(fold(b).split())


def resolve_brand(name: str, brands: Sequence[Brand]) -> Brand | None:
    """The catalog brand the model named: the brand's name or one of its terms (folded), or
    else the one brand `find_brand_hits` finds in the name. Two brands or none → None."""
    if not name.strip():
        return None
    for brand in brands:
        if _same(name, brand.name) or any(
            t.match != "exclude" and _same(name, t.term.lstrip("#@")) for t in brand.terms
        ):
            return brand
    hits = {h.brand for h in find_brand_hits(name, brands)}
    if len(hits) != 1:
        return None
    (only,) = hits
    return next(b for b in brands if b.name == only)


@dataclass(frozen=True)
class VisualExposure:
    brand: str
    category: str
    exposure_type: Literal["organic_visual", "safety_risk"]
    tile_index: int
    timestamp_sec: int
    frame_path: str
    confidence: float
    matched_text: str


@dataclass
class VisualResult:
    exposures: list[VisualExposure]
    unknown: list[str]


def _apply_overrides(
    finding: VisualFinding, external_id: str, overrides: Sequence[VisualOverride]
) -> VisualFinding | None:
    for override in overrides:
        if override.external_id == external_id and _same(override.brand, finding.brand):
            if override.action == "drop":
                return None
            return finding.model_copy(update={"brand": override.new_brand})
    return finding


def visual_exposures(
    findings: Sequence[VisualFinding],
    brands: Sequence[Brand],
    times: Sequence[float],
    frames: Sequence[str],
    *,
    external_id: str,
    paid_brands: Collection[str] = (),
    overrides: Sequence[VisualOverride] = (),
) -> VisualResult:
    """Layer 3 rows for one post (Design 6). Never `paid_ad`: a frame shows a brand, not a
    deal. Logos, products and text need a catalog brand; risks are stored either way. One row
    per brand: a risk beats a sighting, then the highest confidence, then the lowest tile."""
    paid = {" ".join(fold(b).split()) for b in paid_brands}
    best: dict[str, VisualExposure] = {}
    unknown: list[str] = []
    for raw in findings:
        finding = _apply_overrides(raw, external_id, overrides)
        if finding is None or finding.confidence < MIN_VISUAL_CONFIDENCE:
            continue
        brand = resolve_brand(finding.brand, brands)
        if finding.kind == "risk":
            if brand is not None:
                name, category = brand.name, brand.category
            else:
                category = finding.risk_category or "other"
                name = category.replace("_", " ").capitalize()
            kind: Literal["organic_visual", "safety_risk"] = "safety_risk"
        else:
            if brand is None:
                label = finding.brand.strip()
                if label and label not in unknown:
                    unknown.append(label)
                continue
            if " ".join(fold(brand.name).split()) in paid:
                continue
            name, category, kind = brand.name, brand.category, "organic_visual"
        i = finding.tile_index
        where = f"{finding.kind}, tile {i}, {tile_label(times[i])}"
        exposure = VisualExposure(
            brand=name,
            category=category,
            exposure_type=kind,
            tile_index=i,
            timestamp_sec=int(times[i]),
            frame_path=frames[i],
            confidence=finding.confidence,
            matched_text=f"{finding.description} [{where}]",
        )
        key = fold(name)
        current = best.get(key)
        if current is None or _visual_rank(exposure) < _visual_rank(current):
            best[key] = exposure
    ordered = sorted(best.values(), key=lambda e: (e.tile_index, e.brand))
    return VisualResult(ordered, unknown)


def _visual_rank(exposure: VisualExposure) -> tuple[int, float, int]:
    return (exposure.exposure_type != "safety_risk", -exposure.confidence, exposure.tile_index)
