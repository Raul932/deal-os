"""Brand detection. No database writes: `ledger.py` stores what this finds.

- Layer 1: rule-based detection of paid brand collaborations in a post's text. Pure: no
  network.
- Layer 2 (audio): a dictionary match on each transcript chunk, then one model call per video
  through `call_llm`, with only the matching chunks; every answer is checked against the
  transcript and timed to the caption line where the quote begins.
- Layer 3 (visual): the mapping of contact-sheet sightings to ledger rows. Pure."""

import csv
import json
import re
import sqlite3
import unicodedata
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, Field

from app.config import SEED_DIR
from app.models.schemas import AudioMention, VisualDetection
from app.services.contact_sheet import tile_label
from app.services.llm import ModelClient, call_llm
from app.services.transcripts import Chunk

MatchMode = Literal["word", "case", "tag", "exclude"]
Strength = Literal["strong", "weak"]
DisclosureMatch = Literal["anywhere", "label"]

MATCH_MODES: frozenset[str] = frozenset({"word", "case", "tag", "exclude"})
STRENGTHS: frozenset[str] = frozenset({"strong", "weak"})
DISCLOSURE_MATCHES: frozenset[str] = frozenset({"anywhere", "label"})

BRAND_TERMS_PATH = SEED_DIR / "brand_terms.csv"
DISCLOSURE_TERMS_PATH = SEED_DIR / "disclosure_terms.csv"

CONFIDENCE: dict[str, float] = {"platform": 0.95, "strong": 0.9, "weak": 0.6}
# The platform's own paid label, named in the evidence snippet.
PLATFORM_SIGNALS: dict[str, str] = {
    "tiktok": "TikTok paid partnership",
    "instagram": "Instagram paid partnership",
    "youtube": "YouTube paid promotion",
}
PLATFORM_SIGNAL = PLATFORM_SIGNALS["tiktok"]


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
    platform: str = "tiktok",
) -> list[Detection]:
    """One detection per brand that is named together with a paid signal (Design 5): a
    strong term anywhere (0.9), the platform's paid flag (0.95), or a weak term on the
    brand's line (0.6). The highest signal wins. A brand with no signal gives nothing."""
    categories = {b.name: b.category for b in brands}
    found = find_disclosures(text, disclosures)
    strong = [d for d in found if d.term.strength == "strong"]
    weak = [d for d in found if d.term.strength == "weak"]
    best: dict[str, tuple[float, BrandHit, str]] = {}
    for hit in find_brand_hits(text, brands):
        signals: list[tuple[float, str]] = []
        if is_sponsored:
            signal = PLATFORM_SIGNALS.get(platform, f"{platform} paid label")
            signals.append((CONFIDENCE["platform"], signal))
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


UNKNOWN_CATEGORY = "uncategorized"
_COAUTHOR_LINE = re.compile(r"^Co-authors:(.*)$", re.MULTILINE)
_MENTION = re.compile(r"(?<![\w.@])@([A-Za-z0-9_](?:[A-Za-z0-9._]{0,28}[A-Za-z0-9_])?)")


def tagged_account(text: str, owner: str | Sequence[str | None] | None = None) -> str | None:
    """The account a post tags as its partner: the first co-author, else the first @mention
    (the creator's own handle, or every own handle when a list, left out). Without the `@`,
    as written."""
    owners = [owner] if isinstance(owner, str) or owner is None else list(owner)
    own = {(o or "").strip().lstrip("@").lower() for o in owners} - {""}
    lines = [m.group(1) for m in _COAUTHOR_LINE.finditer(text)]
    for source in (*lines, text):
        for m in _MENTION.finditer(source):
            if m.group(1).lower() not in own:
                return m.group(1)
    return None


def detect_unknown_brand(
    text: str,
    is_sponsored: bool,
    disclosures: Sequence[DisclosureTerm],
    platform: str,
    owner: str | Sequence[str | None] | None = None,
    *,
    is_story: bool = False,
) -> Detection | None:
    """For a disclosed Instagram post or TikTok story that names no catalog brand: the account
    it tags, as a brand outside the catalog (#93, #114). Disclosed means the platform's paid
    label or a strong disclosure term. `None` when the post is not disclosed or tags nobody."""
    if platform != "instagram" and not (platform == "tiktok" and is_story):
        return None
    strong = [d for d in find_disclosures(text, disclosures) if d.term.strength == "strong"]
    if not is_sponsored and not strong:
        return None
    account = tagged_account(text, owner)
    if account is None:
        return None
    if is_sponsored:
        confidence, signal = CONFIDENCE["platform"], PLATFORM_SIGNALS[platform]
        at = text.find(f"@{account}")
        start, end = (at, at + len(account) + 1) if at >= 0 else (0, 0)
    else:
        confidence, signal = CONFIDENCE["strong"], text[strong[0].start : strong[0].end]
        start, end = strong[0].start, strong[0].end
    return Detection(account, UNKNOWN_CATEGORY, confidence, snippet(text, start, end, signal))


# --- Layer 2: audio ----------------------------------------------------------------------


def speech_brands(brands: Sequence[Brand]) -> list[Brand]:
    """Auto captions are lower case with no `#` or `@`: `case` and `tag` terms become `word`
    terms (a tag without its sign). `exclude` phrases still apply."""
    out: list[Brand] = []
    for brand in brands:
        terms: list[BrandTerm] = []
        for t in brand.terms:
            if t.match == "case":
                t = BrandTerm(t.brand, t.term, "word")
            elif t.match == "tag":
                t = BrandTerm(t.brand, t.term.lstrip("#@"), "word")
            if t.term.strip() and t not in terms:
                terms.append(t)
        out.append(Brand(brand.name, brand.category, tuple(terms)))
    return out


@dataclass(frozen=True)
class AudioCandidate:
    chunk: Chunk
    brands: tuple[str, ...]


def match_chunks(chunks: Sequence[Chunk], brands: Sequence[Brand]) -> list[AudioCandidate]:
    """The chunks that name at least one brand, with the names they matched."""
    found: list[AudioCandidate] = []
    for chunk in chunks:
        names = sorted({hit.brand for hit in find_brand_hits(chunk.text, brands)})
        if names:
            found.append(AudioCandidate(chunk, tuple(names)))
    return found


class AudioMentionList(BaseModel):
    """LLM schema (backend only): every brand mention the model confirms in one video."""

    mentions: list[AudioMention]


@dataclass(frozen=True)
class AudioHit:
    brand: str
    category: str
    is_sponsored: bool
    quote: str
    timestamp_sec: int
    confidence: float


def _normalize(text: str) -> str:
    """Folded, only letters, digits and spaces, whitespace collapsed."""
    kept = "".join(c if c.isalnum() or c.isspace() else " " for c in fold(text))
    return " ".join(kept.split())


def locate_quote(chunk: Chunk, quote: str) -> int | None:
    """The second (floor) of the line where `quote` begins in the chunk, compared folded with
    punctuation dropped and on word boundaries; `None` when it is not there."""
    needle = _normalize(quote)
    if not needle:
        return None
    joined = ""
    starts: list[tuple[int, float]] = []
    for line in chunk.lines:
        text = _normalize(line.text)
        if not text:
            continue
        starts.append((len(joined) + 1, line.start_sec))
        joined += " " + text
    at = (joined + " ").find(" " + needle + " ")
    if at < 0:
        return None
    second = max((sec for offset, sec in starts if offset <= at + 1), default=starts[0][1])
    return int(second)


def _audio_user_text(title: str | None, candidates: Sequence[AudioCandidate]) -> str:
    parts = [f"VIDEO: {title or '(no title)'}"]
    for c in candidates:
        parts.append(
            f"\nPIECE {c.chunk.start_sec}s-{c.chunk.end_sec}s (matched: {', '.join(c.brands)})"
        )
        parts.extend(f"[{int(line.start_sec)}] {line.text}" for line in c.chunk.lines)
    return "\n".join(parts)


def verify_audio(
    title: str | None,
    candidates: Sequence[AudioCandidate],
    brands: Sequence[Brand],
    *,
    client: ModelClient | None = None,
) -> tuple[list[AudioHit], int]:
    """One model call for the video's matching chunks; none when there are no candidates.
    A mention is kept when its quote names its brand and is found in a piece that matched that
    brand; its second is the caption line's in that piece (the one holding the model's
    timestamp when the quote repeats), not the model's. Returns the kept hits
    and the number dropped."""
    if not candidates:
        return [], 0
    answer = call_llm(
        "verify_audio_mention",
        _audio_user_text(title, candidates),
        AudioMentionList,
        client=client,
    )
    by_name = {b.name.casefold(): b for b in brands}
    spoken = {b.name.casefold(): b for b in speech_brands(brands)}
    kept: list[AudioHit] = []
    dropped = 0
    for m in answer.mentions:
        brand = by_name.get(m.brand.strip().casefold())
        second = None
        if brand is not None and find_brand_hits(m.quote, [spoken[brand.name.casefold()]]):
            # Only the pieces that matched this brand, and only a quote that names it.
            own = [c for c in candidates if brand.name in c.brands]
            found = [(c.chunk, s) for c in own if (s := locate_quote(c.chunk, m.quote)) is not None]
            if found:
                in_range = [s for ch, s in found if ch.start_sec <= m.timestamp_sec < ch.end_sec]
                second = in_range[0] if in_range else found[0][1]
        if brand is None or second is None:
            dropped += 1
            continue
        confidence = min(1.0, max(0.0, m.confidence))
        kept.append(
            AudioHit(brand.name, brand.category, m.is_sponsored, m.quote, second, confidence)
        )
    return kept, dropped


def best_per_brand(hits: Sequence[AudioHit]) -> list[AudioHit]:
    """One hit per brand: sponsored first, then the most confident, then the earliest."""
    best: dict[str, AudioHit] = {}
    for hit in sorted(hits, key=lambda h: (not h.is_sponsored, -h.confidence, h.timestamp_sec)):
        best.setdefault(hit.brand, hit)
    return sorted(best.values(), key=lambda h: (h.timestamp_sec, h.brand))


def audio_hits(
    title: str | None,
    chunks: Sequence[Chunk],
    brands: Sequence[Brand],
    *,
    client: ModelClient | None = None,
) -> tuple[list[AudioHit], int]:
    """Layer 2 for one video: the dictionary match, one model call when a chunk names a brand
    (none otherwise), then one hit per brand. Returns the hits and the number of answers
    dropped. Raises `LlmError` and `CacheMissError` as `verify_audio` does."""
    candidates = match_chunks(chunks, speech_brands(brands))
    hits, dropped = verify_audio(title, candidates, brands, client=client)
    return best_per_brand(hits), dropped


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


def shown_visual(
    findings: Sequence[VisualFinding], external_id: str, overrides: Sequence[VisualOverride]
) -> list[VisualFinding]:
    """The sightings worth showing for one post: hand-check overrides applied, and those below
    `MIN_VISUAL_CONFIDENCE` dropped (the same rules `visual_exposures` stores by)."""
    shown: list[VisualFinding] = []
    for raw in findings:
        finding = _apply_overrides(raw, external_id, overrides)
        if finding is not None and finding.confidence >= MIN_VISUAL_CONFIDENCE:
            shown.append(finding)
    return shown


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
    per brand and kind: a risk on a brand that is also sighted is stored under its risk label.
    Among rows of one name, the highest confidence wins, then the lowest tile."""
    paid = {" ".join(fold(b).split()) for b in paid_brands}
    sightings: dict[str, VisualExposure] = {}
    risks: dict[str, VisualExposure] = {}
    unknown: list[str] = []
    for finding in shown_visual(findings, external_id, overrides):
        brand = resolve_brand(finding.brand, brands)
        if finding.kind == "risk":
            # A risk is stored under its risk category, never the brand's: alcohol on a Lidl
            # bag is still `alcohol`, so it matches the brief's exclusion.
            category = finding.risk_category or (brand.category if brand else "other")
            name = brand.name if brand else _risk_label(category)
            kind: Literal["organic_visual", "safety_risk"] = "safety_risk"
            target = risks
        else:
            if brand is None:
                label = finding.brand.strip()
                if label and label not in unknown:
                    unknown.append(label)
                continue
            if " ".join(fold(brand.name).split()) in paid:
                continue
            name, category, kind = brand.name, brand.category, "organic_visual"
            target = sightings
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
        _keep_best(target, exposure)
    best = dict(sightings)
    for key, risk in risks.items():
        if key in sightings:
            # The ledger holds one row per (post, brand, detector): a risk on a brand that is
            # also sighted keeps its own row under the risk's label, so neither is lost.
            risk = replace(
                risk,
                brand=_risk_label(risk.category),
                matched_text=f"{risk.brand}: {risk.matched_text}",
            )
        _keep_best(best, risk)
    ordered = sorted(best.values(), key=lambda e: (e.tile_index, e.brand))
    return VisualResult(ordered, unknown)


def _risk_label(category: str) -> str:
    return category.replace("_", " ").capitalize()


def _keep_best(rows: dict[str, VisualExposure], exposure: VisualExposure) -> None:
    key = fold(exposure.brand)
    current = rows.get(key)
    if current is None or _visual_rank(exposure) < _visual_rank(current):
        rows[key] = exposure


def _visual_rank(exposure: VisualExposure) -> tuple[int, float, int]:
    return (exposure.exposure_type != "safety_risk", -exposure.confidence, exposure.tile_index)
