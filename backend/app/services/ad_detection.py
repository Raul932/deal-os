"""The Live URL Analyzer's ad check (#183): one model call reads the whole post and names every
brand it advertises, catalog or not. The model's evidence is checked here against the post,
word for word. Only checked evidence is kept, and the code sets the verdict, not the model.
Nothing here writes to the ledger or the catalog."""

import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from app.models.schemas import AdBrand, AdEvidence, AdKind, AdVerdict
from app.services.content import IngestedPost
from app.services.detection import (
    AudioHit,
    Brand,
    Detection,
    VisualFinding,
    find_brand_hits,
    fold,
    locate_quote,
    resolve_brand,
)
from app.services.llm import ModelClient, call_llm
from app.services.transcripts import Chunk

# --- the model's answer (LLM schema) -------------------------------------------------------


class ModelEvidence(BaseModel):
    source: Literal["title", "description", "tags", "speech", "screen"]
    quote: str
    timestamp_sec: int | None = None
    tile_index: int | None = Field(None, ge=0, le=8)


class ModelBrand(BaseModel):
    brand: str
    kind: AdKind
    evidence: list[ModelEvidence]


class AdFindings(BaseModel):
    brands: list[ModelBrand]


# --- evidence checks -----------------------------------------------------------------------


def _words(text: str) -> str:
    """Folded, letters, digits and spaces only, whitespace collapsed."""
    kept = "".join(c if c.isalnum() or c.isspace() else " " for c in fold(text))
    return " ".join(kept.split())


def _in_text(quote: str, text: str | None) -> bool:
    needle = _words(quote)
    return bool(needle) and f" {needle} " in f" {_words(text or '')} "


def _speech_second(quote: str, model_second: int | None, chunks: Sequence[Chunk]) -> int | None:
    """The caption line's second where the quote starts: in the piece that holds the model's
    second when the quote is there, else the first piece that has it. A quote that crosses
    the boundary of two pieces is looked up in each piece joined with the next one."""
    found: list[tuple[Chunk, int]] = []
    for i, chunk in enumerate(chunks):
        second = locate_quote(chunk, quote)
        if second is None and i + 1 < len(chunks):
            joined = Chunk(
                chunk.start_sec, chunks[i + 1].end_sec, (*chunk.lines, *chunks[i + 1].lines)
            )
            second = locate_quote(joined, quote)
        if second is not None:
            found.append((chunk, second))
    if not found:
        return None
    if model_second is not None:
        for chunk, second in found:
            if chunk.start_sec <= model_second < chunk.end_sec:
                return second
    return found[0][1]


MIN_QUOTE_WORDS = 4
MIN_QUOTE_CHARS = 20
FUZZY_NAME_RATIO = 0.8


def _long_enough(quote: str) -> bool:
    text = _words(quote)
    return len(text.split()) >= MIN_QUOTE_WORDS or len(text) >= MIN_QUOTE_CHARS


def _names_brand(quote: str, names: Sequence[str], *, heard: bool) -> bool:
    """The quote holds one of the brand's names (a short name as a whole word). Spoken quotes
    also take a close spelling ("elfie" for "Elfi", "globo" for "Glovo"), as captions mishear names."""
    words = _words(quote).split()
    padded = f" {' '.join(words)} "
    for name in (_words(n) for n in names):
        if not name:
            continue
        # A long name also counts inside a promo code ("GLOVO20"); a short one needs its own word.
        if (name in padded) if len(name) >= 5 else (f" {name} " in padded):
            return True
        size = len(name.split())
        if not heard or len(name) < 4:
            continue
        for i in range(len(words) - size + 1):
            window = " ".join(words[i : i + size])
            if len(window) >= 4 and (
                window.startswith(name)
                or name.startswith(window)
                or SequenceMatcher(None, window, name).ratio() >= FUZZY_NAME_RATIO
            ):
                return True
    return False


def _screen_tile(
    brand: str, evidence: ModelEvidence, visual: Sequence[VisualFinding]
) -> int | None:
    """The tile of a vision item that the evidence names (by its quote or its brand). With a
    model tile, the item must be on that tile."""
    names = [_words(evidence.quote), _words(brand)]

    def matches(item: VisualFinding) -> bool:
        seen = f" {_words(item.brand)} {_words(item.description)} "
        return any(name and f" {name} " in seen for name in names)

    for item in visual:
        if matches(item) and evidence.tile_index in (None, item.tile_index):
            return item.tile_index
    return None


def _tags_text(post: IngestedPost) -> str:
    return " ".join(f"#{h.lstrip('#')}" for h in post.hashtags if h.strip("# "))


def _checked(
    brand: str,
    names: Sequence[str],
    evidence: ModelEvidence,
    post: IngestedPost,
    chunks: Sequence[Chunk],
    visual: Sequence[VisualFinding],
) -> AdEvidence | None:
    if evidence.source == "screen":
        tile = _screen_tile(brand, evidence, visual)
        if tile is None:
            return None
        return AdEvidence(source="screen", quote=evidence.quote, tile_index=tile)
    # Text and speech quotes must be long enough and must name the brand: a short or generic
    # quote ("link in bio") is in almost every post and proves nothing about this brand.
    if not _long_enough(evidence.quote):
        return None
    if not _names_brand(evidence.quote, names, heard=evidence.source == "speech"):
        return None
    if evidence.source == "speech":
        second = _speech_second(evidence.quote, evidence.timestamp_sec, chunks)
        if second is None:
            return None
        return AdEvidence(source="speech", quote=evidence.quote, timestamp_sec=second)
    corpus = {"title": post.title, "description": post.caption, "tags": _tags_text(post)}
    if not _in_text(evidence.quote, corpus[evidence.source]):
        return None
    return AdEvidence(source=evidence.source, quote=evidence.quote)


def check_evidence(
    findings: AdFindings,
    post: IngestedPost,
    chunks: Sequence[Chunk],
    visual: Sequence[VisualFinding],
    brands: Sequence[Brand],
) -> tuple[list[AdBrand], int]:
    """The model's brands with only the evidence found in the post, and the number of evidence
    items dropped. A brand with no evidence left is dropped. A catalog brand takes its catalog
    name; brands with the same name are merged, `disclosed` over `promotional`."""
    kept: dict[str, AdBrand] = {}
    dropped = 0
    for model_brand in findings.brands:
        name = model_brand.brand.strip()
        catalog = resolve_brand(name, brands)
        names = [name]
        if catalog:
            names += [t.term.lstrip("#@") for t in catalog.terms if t.match != "exclude"]
        evidence: list[AdEvidence] = []
        for item in model_brand.evidence:
            checked = _checked(name, names, item, post, chunks, visual)
            if checked is None:
                dropped += 1
            elif checked not in evidence:
                evidence.append(checked)
        if not name or not evidence:
            continue
        display = catalog.name if catalog else name
        key = _words(display)
        current = kept.get(key)
        if current is None:
            kept[key] = AdBrand(
                brand=display,
                in_catalog=catalog is not None,
                kind=model_brand.kind,
                evidence=evidence,
            )
            continue
        current.evidence.extend(e for e in evidence if e not in current.evidence)
        if model_brand.kind == "disclosed":
            current.kind = "disclosed"
    return list(kept.values()), dropped


# --- the model input and the call ----------------------------------------------------------

MAX_TRANSCRIPT_CHARS = 40_000
YOUTUBE_AD_LIMIT_S = 15.0  # a 40,000-character transcript took 8.7 s on Gemini Flash
TIKTOK_AD_LIMIT_S = 30.0
PROMPT = "detect_ad"


def _section(name: str, lines: Sequence[str]) -> str:
    return f"{name}:\n" + "\n".join(lines) if lines else f"{name}: (none)"


def _transcript_lines(chunks: Sequence[Chunk]) -> tuple[list[str], int | None]:
    """`[second] text` per caption line, up to `MAX_TRANSCRIPT_CHARS`; the second of the
    first line left out, or None when nothing was cut."""
    out: list[str] = []
    size = 0
    for chunk in chunks:
        for line in chunk.lines:
            text = " ".join(line.text.split())
            if not text:
                continue
            row = f"[{int(line.start_sec)}] {text}"
            if size + len(row) + 1 > MAX_TRANSCRIPT_CHARS:
                return out, int(line.start_sec)
            out.append(row)
            size += len(row) + 1
    return out, None


def ad_input(
    post: IngestedPost,
    chunks: Sequence[Chunk],
    visual: Sequence[VisualFinding],
    text_brands: Sequence[str],
) -> tuple[str, int | None]:
    """The user message of the ad check, and the second where the transcript was cut (None
    when it was sent whole)."""
    transcript, cut_at = _transcript_lines(chunks)
    screen = [f"tile {v.tile_index}, {v.kind}: {v.brand} ({v.description})" for v in visual]
    tags = _tags_text(post)
    parts = [
        f"PLATFORM: {post.platform}",
        f"PAID FLAG: {'yes' if post.is_sponsored else 'no'}",
        f"TITLE: {post.title or '(none)'}",
        _section("DESCRIPTION", [post.caption] if post.caption and post.caption.strip() else []),
        f"TAGS: {tags or '(none)'}",
        f"ALREADY FOUND IN THE TEXT: {', '.join(text_brands) or '(none)'}",
        _section("TRANSCRIPT", transcript),
        _section("SCREEN", screen),
    ]
    return "\n".join(parts), cut_at


@dataclass(frozen=True)
class AdCheck:
    brands: list[AdBrand]
    dropped: int
    cut_at_sec: int | None


def run_ad_check(
    post: IngestedPost,
    chunks: Sequence[Chunk],
    visual: Sequence[VisualFinding],
    text_brands: Sequence[str],
    brands: Sequence[Brand],
    *,
    client: ModelClient | None,
    limit_s: float,
) -> AdCheck:
    """One model call, at most `limit_s` seconds, then the evidence checks. Raises `LlmError`
    and `CacheMissError` as `call_llm` does, and `TimeoutError` past the limit (the call's
    thread is left to finish on its own)."""
    text, cut_at = ad_input(post, chunks, visual, text_brands)
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(call_llm, PROMPT, text, AdFindings, client=client)
        try:
            findings = future.result(timeout=limit_s)
        except FuturesTimeout:
            raise TimeoutError(f"no answer in {limit_s:g} s") from None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    kept, dropped = check_evidence(findings, post, chunks, visual, brands)
    return AdCheck(kept, dropped, cut_at)


# --- merge with Layers 1 and 2, and the verdict -----------------------------------------------


_SNIPPET_SIGNAL = re.compile(r"\s*\[[^\]]*\]$")


def _around(text: str, start: int, end: int, width: int = 60) -> str:
    """The raw text around a hit, cut at word boundaries, no marks added."""
    lo, hi = max(0, start - width), min(len(text), end + width)
    if lo > 0 and text[lo - 1].strip():
        lo = next((i + 1 for i in range(lo, start) if text[i].isspace()), start)
    if hi < len(text) and text[hi].strip():
        hi = next((i for i in range(hi, end, -1) if text[i - 1].isspace()), end)
    return " ".join(text[lo:hi].split())


def _text_evidence(
    detection: Detection, post: IngestedPost | None, brands: Sequence[Brand]
) -> AdEvidence:
    """A Layer 1 hit as evidence: the field it was found in and the raw text around it. Without
    the post, the snippet with its marks removed."""
    brand = next((b for b in brands if b.name == detection.brand), None)
    if post is not None and brand is not None:
        fields: tuple[tuple[Literal["title", "description", "tags"], str | None], ...] = (
            ("title", post.title),
            ("description", post.caption),
            ("tags", _tags_text(post)),
        )
        for source, text in fields:
            hits = find_brand_hits(text, [brand]) if text else []
            if text and hits:
                return AdEvidence(source=source, quote=_around(text, hits[0].start, hits[0].end))
    quote = _SNIPPET_SIGNAL.sub("", detection.matched_text).strip("… ")
    return AdEvidence(source="description", quote=quote)


def merge_brands(
    checked: Sequence[AdBrand],
    text: Sequence[Detection],
    audio: Sequence[AudioHit],
    brands: Sequence[Brand],
    post: IngestedPost | None = None,
) -> list[AdBrand]:
    """The ad check's brands plus the Layer 1 hits and the sponsored Layer 2 hits, one entry per
    brand, `disclosed` over `promotional`, evidence from both without duplicates. Disclosed
    brands first, then by name."""
    merged: dict[str, AdBrand] = {}

    def add(item: AdBrand) -> None:
        key = _words(item.brand)
        current = merged.get(key)
        if current is None:
            merged[key] = item.model_copy(deep=True)
            return
        current.evidence.extend(e for e in item.evidence if e not in current.evidence)
        if item.kind == "disclosed":
            current.kind = "disclosed"
        current.in_catalog = current.in_catalog or item.in_catalog

    def in_catalog(name: str) -> bool:
        return resolve_brand(name, brands) is not None

    for item in checked:
        add(item)
    for d in text:
        evidence = _text_evidence(d, post, brands)
        add(
            AdBrand(
                brand=d.brand, in_catalog=in_catalog(d.brand), kind="disclosed", evidence=[evidence]
            )
        )
    for h in audio:
        if not h.is_sponsored:
            continue
        evidence = AdEvidence(source="speech", quote=h.quote, timestamp_sec=h.timestamp_sec)
        add(
            AdBrand(
                brand=h.brand, in_catalog=in_catalog(h.brand), kind="disclosed", evidence=[evidence]
            )
        )
    return sorted(merged.values(), key=lambda b: (b.kind != "disclosed", fold(b.brand)))


def spoken_ad_hits(
    checked: Sequence[AdBrand], audio: Sequence[AudioHit], brands: Sequence[Brand]
) -> list[AudioHit]:
    """A catalog brand the ad check found disclosed in speech that Layer 2 did not report, as
    a sponsored audio hit. Layer 2 sends a chunk to the model only when a brand term matches
    the words, so a spoken spelling that is not a term ("elfie" for "Elfi") never reaches it.
    The quote is already checked against the captions."""
    known = {fold(h.brand) for h in audio}
    extra: list[AudioHit] = []
    for item in checked:
        catalog = resolve_brand(item.brand, brands) if item.in_catalog else None
        spoken = next((e for e in item.evidence if e.source == "speech"), None)
        if catalog is None or spoken is None or item.kind != "disclosed":
            continue
        if fold(catalog.name) in known or spoken.timestamp_sec is None:
            continue
        known.add(fold(catalog.name))
        extra.append(
            AudioHit(catalog.name, catalog.category, True, spoken.quote, spoken.timestamp_sec, 0.8)
        )
    return extra


def _mmss(second: int) -> str:
    return f"{second // 60}:{second % 60:02d}"


def _where(evidence: AdEvidence) -> str:
    match evidence.source:
        case "speech":
            return f"at {_mmss(evidence.timestamp_sec or 0)}"
        case "screen":
            if evidence.tile_index is None:
                return "on screen"
            return f"on screen, tile {evidence.tile_index + 1}"
        case "paid_flag":
            return "by the paid label"
        case _:
            return f"in the {evidence.source}"


PAID_LABEL_QUOTE = "Platform paid label"


def ad_verdict(is_sponsored: bool, merged: Sequence[AdBrand]) -> AdVerdict:
    """`ad` with the paid flag or a disclosed brand, `likely_ad` with brands but no disclosure,
    `not_ad` with no brand. With the flag on, every brand is disclosed and gets the paid
    label as its first evidence."""
    brands = [b.model_copy(deep=True) for b in merged]
    if is_sponsored:
        label = AdEvidence(source="paid_flag", quote=PAID_LABEL_QUOTE)
        for b in brands:
            b.kind = "disclosed"
            b.evidence.insert(0, label)
    lead = brands[0] if brands else None
    lead_evidence = (
        next((e for e in lead.evidence if e.source != "paid_flag"), None) if lead else None
    )
    named = f"{lead.brand} {_where(lead_evidence)}" if lead and lead_evidence else None
    if is_sponsored:
        return AdVerdict(
            verdict="ad", reason=f"Paid flag on; {named or 'no brand named'}", brands=brands
        )
    if lead is None:
        return AdVerdict(verdict="not_ad", reason="No brand is advertised", brands=[])
    if lead.kind == "disclosed":
        return AdVerdict(verdict="ad", reason=f"Disclosed: {named}", brands=brands)
    return AdVerdict(verdict="likely_ad", reason=f"{named}, no disclosure", brands=brands)
