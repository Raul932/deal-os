"""The Live URL Analyzer's ad check (#183): one model call reads the whole post and names every
brand it advertises, catalog or not. The model's evidence is checked here against the post,
word for word. Only checked evidence is kept, and the code sets the verdict, not the model.
Nothing here writes to the ledger or the catalog."""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field

from app.models.schemas import AdBrand, AdEvidence, AdKind
from app.services.content import IngestedPost
from app.services.detection import Brand, VisualFinding, fold, locate_quote, resolve_brand
from app.services.transcripts import Chunk

# --- the model's answer (LLM schema) -------------------------------------------------------


class ModelEvidence(BaseModel):
    source: Literal["title", "description", "speech", "screen"]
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
    second when the quote is there, else the first piece that has it."""
    found = [(c, s) for c in chunks if (s := locate_quote(c, quote)) is not None]
    if not found:
        return None
    if model_second is not None:
        for chunk, second in found:
            if chunk.start_sec <= model_second < chunk.end_sec:
                return second
    return found[0][1]


def _screen_tile(
    brand: str, evidence: ModelEvidence, visual: Sequence[VisualFinding]
) -> int | None:
    """The tile of a vision item that the evidence names (by its quote or its brand). With a
    model tile, the item must be on that tile."""
    names = [_words(evidence.quote), _words(brand)]

    def matches(item: VisualFinding) -> bool:
        seen = f"{_words(item.brand)} {_words(item.description)}"
        return any(name and name in seen for name in names)

    for item in visual:
        if matches(item) and evidence.tile_index in (None, item.tile_index):
            return item.tile_index
    return None


def _checked(
    brand: str,
    evidence: ModelEvidence,
    post: IngestedPost,
    chunks: Sequence[Chunk],
    visual: Sequence[VisualFinding],
) -> AdEvidence | None:
    match evidence.source:
        case "speech":
            second = _speech_second(evidence.quote, evidence.timestamp_sec, chunks)
            if second is None:
                return None
            return AdEvidence(source="speech", quote=evidence.quote, timestamp_sec=second)
        case "screen":
            tile = _screen_tile(brand, evidence, visual)
            if tile is None:
                return None
            return AdEvidence(source="screen", quote=evidence.quote, tile_index=tile)
        case "title":
            ok = _in_text(evidence.quote, post.title)
        case "description":
            ok = _in_text(evidence.quote, post.caption)
    return AdEvidence(source=evidence.source, quote=evidence.quote) if ok else None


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
        evidence: list[AdEvidence] = []
        for item in model_brand.evidence:
            checked = _checked(name, item, post, chunks, visual)
            if checked is None:
                dropped += 1
            elif checked not in evidence:
                evidence.append(checked)
        if not name or not evidence:
            continue
        catalog = resolve_brand(name, brands)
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
