"""Production graph steps: a script becomes scenes, each scene gets a safety verdict, and the
safe scenes give validated placement opportunities, priced by integration level and the cast's
reach. The cast's paid deals then block rival sponsors, the catalog gives each slot its
sponsors, and Claude writes a Before / After rewrite. The analyze graph (#25) runs them as
LangGraph steps and saves the slots for review."""

import itertools
import logging
import re
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Self, TypedDict

from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)
from pydantic import BaseModel, model_validator

from app.config import load_categories
from app.graphs.events import Update, step, stream_events
from app.models.db import connect
from app.models.schemas import (
    BlockedBrand,
    BudgetTier,
    CastMemberInput,
    Exposure,
    ProductionAnalyzeEvent,
    ProductionType,
    RunEvent,
    Scene,
    SceneAnalysis,
    SceneOpportunity,
    SceneRewrite,
    Sponsor,
    SuggestedBrand,
)
from app.services.cache import CacheMissError
from app.services.creators import DEFAULT_COOLDOWN_DAYS, EXPOSURE_SELECT, exposure_from_row
from app.services.internal_assets import InternalSlotDraft, place_internal_assets
from app.services.llm import LlmError, LlmValidationError, ModelClient, call_llm
from app.services.orgs import brand_key, fold, list_sponsors, match_sponsor
from app.services.own_assets import list_assets
from app.services.pricing import slot_price
from app.services.productions import production_raw
from app.services.scenes import normalize_match, split_by_headings
from app.services.severity import age_days
from app.services.slots import get_analysis, save_analysis

logger = logging.getLogger(__name__)

BATCH_SIZE = 4
BATCH_TRIES = 2  # a batch is retried once on a transient LLM error (429, timeout)
RETRY_DELAY_S = 2.0


class SegmentHeading(BaseModel):
    """LLM schema (backend only): one segment of an outline, by its heading line."""

    scene_number: int
    heading: str


class SegmentHeadings(BaseModel):
    """LLM schema (backend only): the heading lines of an outline's segments, in order. The
    bodies are cut from the script by `split_scenes`, so the model copies nothing else."""

    segments: list[SegmentHeading]


class OutlineType(BaseModel):
    """LLM schema (backend only): what kind of production an outline is (#116). Asked in a
    call of its own, so the split's schema and prompt, and their cached answers, are
    unchanged."""

    production_type: ProductionType


def _heading_lines(raw: str) -> list[str]:
    return raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _heading_indices(raw: str, headings: Sequence[str]) -> list[int] | None:
    """The line of the script where each heading is, in order; None when one is not there."""
    lines = [normalize_match(line) for line in _heading_lines(raw)]
    found: list[int] = []
    cursor = 0
    for heading in headings:
        wanted = normalize_match(heading)
        index = next((i for i in range(cursor, len(lines)) if wanted and lines[i] == wanted), None)
        if index is None:
            return None
        found.append(index)
        cursor = index + 1
    return found


def _segment_schema(raw: str) -> type[SegmentHeadings]:
    """`SegmentHeadings` that also checks the headings against the script `raw`: at least
    one, each number once, each heading a line of the script, in script order. A failure
    triggers `call_llm`'s one retry. Same JSON schema, so the same cache key."""

    class SegmentHeadings(_SegmentHeadings):
        @model_validator(mode="after")
        def _in_script(self) -> Self:
            if not self.segments:
                raise ValueError("the outline has at least one segment")
            numbers = [s.scene_number for s in self.segments]
            if len(set(numbers)) != len(numbers):
                raise ValueError("every segment has its own scene_number")
            if _heading_indices(raw, [s.heading for s in self.segments]) is None:
                raise ValueError("every heading is a line of the script, in script order")
            return self

    return SegmentHeadings


_SegmentHeadings = SegmentHeadings


def split_scenes(text: str, *, client: ModelClient | None = None) -> list[Scene]:
    """Screenplay headings split by regex with no LLM call; text with no heading (an outline
    or a treatment) is split by Gemini Flash, which names the segment headings and the code
    cuts the bodies from the script. Scenes are sorted by number."""
    scenes = split_by_headings(text)
    if not scenes:
        answer = call_llm("split_scenes", text, _segment_schema(text), client=client)
        lines = _heading_lines(text)
        starts = _heading_indices(text, [s.heading for s in answer.segments]) or []
        ends = [*starts[1:], len(lines)]
        scenes = [
            Scene(
                scene_number=segment.scene_number,
                heading=lines[start].strip(),
                text="\n".join(lines[start + 1 : end]).strip(),
            )
            for segment, start, end in zip(answer.segments, starts, ends, strict=True)
        ]
    return sorted(scenes, key=lambda s: s.scene_number)


def detect_outline_type(text: str, *, client: ModelClient | None = None) -> ProductionType | None:
    """The production type the model reads in an outline or treatment (#116); None when the
    call fails or is not cached (DEMO_MODE), so the guess is kept as it was."""
    try:
        return call_llm("detect_production_type", text, OutlineType, client=client).production_type
    except (LlmError, CacheMissError):
        return None


class SceneSafety(BaseModel):
    """LLM schema (backend only): the safety verdict for one scene. A flagged scene names
    its reason."""

    scene_number: int
    safety_flag: bool
    safety_reason: str | None = None

    @model_validator(mode="after")
    def _flag_has_reason(self) -> Self:
        if self.safety_flag and not (self.safety_reason or "").strip():
            raise ValueError("a flagged scene needs a safety_reason")
        return self


class OpportunityBatch(BaseModel):
    """LLM schema (backend only): verdicts for every scene of a batch, and its spots."""

    scenes: list[SceneSafety]
    opportunities: list[SceneOpportunity]


def _batch_schema(numbers: Sequence[int]) -> type[OpportunityBatch]:
    """`OpportunityBatch` that also needs exactly one verdict per scene of the batch, so a
    scene the model skipped triggers `call_llm`'s retry instead of counting as safe. Same
    JSON schema, so the same cache key."""

    class OpportunityBatch(_OpportunityBatch):
        @model_validator(mode="after")
        def _every_scene_has_a_verdict(self) -> Self:
            if sorted(v.scene_number for v in self.scenes) != sorted(numbers):
                raise ValueError("one safety verdict for every scene of the batch, each once")
            return self

    return OpportunityBatch


_OpportunityBatch = OpportunityBatch


@dataclass(frozen=True)
class Detection:
    scenes: list[SceneAnalysis]
    opportunities: list[SceneOpportunity]
    dropped: int
    failed_scenes: tuple[int, ...] = ()  # scenes of a batch that failed: unsafe, no spots


def batches(scenes: Sequence[Scene], size: int = BATCH_SIZE) -> list[list[Scene]]:
    """Consecutive runs of at most `size` scenes (7 scenes → 4 and 3)."""
    return [list(scenes[i : i + size]) for i in range(0, len(scenes), size)]


def batch_text(scenes: Sequence[Scene]) -> str:
    return "\n\n".join(f"SCENE {s.scene_number}: {s.heading}\n{s.text}" for s in scenes)


def _is_valid(spot: SceneOpportunity, scene: Scene | None, categories: Sequence[str]) -> bool:
    """The spot's scene is in its batch, its category is on the shared list and each of its
    source lines is in the scene, compared after `normalize_match` on both sides (a wrapped
    line, ş for ș or a PDF ligature still match)."""
    if scene is None or spot.category not in categories:
        return False
    haystack = normalize_match(f"{scene.heading}\n{scene.text}")
    lines = [normalize_match(line) for line in spot.source_lines]
    return bool(lines) and all(line and line in haystack for line in lines)


FAILED_REASON = "Not checked: the safety check of this scene failed"


def _failed(scene: Scene) -> SceneAnalysis:
    return SceneAnalysis(
        scene_number=scene.scene_number,
        heading=scene.heading,
        text=scene.text,
        safety_flag=True,
        safety_reason=FAILED_REASON,
    )


def _call_batch(
    batch: list[Scene], categories: Sequence[str], client: ModelClient | None
) -> OpportunityBatch | None:
    """The model's answer for a batch. A transient `LlmError` (429, timeout) is retried after a
    short wait; None when the batch still fails (or the answer never validates)."""
    schema = _batch_schema([s.scene_number for s in batch])
    variables = {"categories": ", ".join(categories)}
    for attempt in range(1, BATCH_TRIES + 1):
        try:
            try:
                return call_llm(
                    "scene_opportunities",
                    batch_text(batch),
                    schema,
                    client=client,
                    variables=variables,
                )
            except CacheMissError:
                # DEMO_MODE: an analysis cached before the fit rubric (#192) was asked with the
                # old prompt. Replay it; without one the batch fails like any LLM failure.
                return call_llm(
                    "scene_opportunities",
                    batch_text(batch),
                    schema,
                    client=client,
                    variables=variables,
                    prompt_file="scene_opportunities_legacy",
                )
        except CacheMissError:
            return None  # not cached in DEMO_MODE: retrying cannot help
        except LlmValidationError:
            return None  # call_llm already retried the answer once
        except LlmError:
            if attempt == BATCH_TRIES:
                return None
            time.sleep(RETRY_DELAY_S)
    return None


def _detect_batch(
    batch: list[Scene], categories: Sequence[str], client: ModelClient | None
) -> tuple[list[SceneAnalysis], list[SceneOpportunity], int]:
    answer = _call_batch(batch, categories, client)
    if answer is None:  # the batch failed: fail closed, the scenes are unsafe with no spots
        return [_failed(scene) for scene in batch], [], 0
    verdicts = {v.scene_number: v for v in answer.scenes}
    analyses: list[SceneAnalysis] = []
    for scene in batch:
        verdict = verdicts.get(scene.scene_number)
        if verdict is None:  # the schema needs a verdict per scene; no verdict is never safe
            analyses.append(_failed(scene))
            continue
        analyses.append(
            SceneAnalysis(
                scene_number=scene.scene_number,
                heading=scene.heading,
                text=scene.text,
                safety_flag=verdict.safety_flag,
                safety_reason=verdict.safety_reason if verdict.safety_flag else None,
            )
        )
    safe = {a.scene_number: s for a, s in zip(analyses, batch, strict=True) if not a.safety_flag}
    valid = [o for o in answer.opportunities if _is_valid(o, safe.get(o.scene_number), categories)]
    # One spot per category per scene (slots are keyed by it): the best score wins, the first
    # of equal scores stays.
    best: dict[tuple[int, str], SceneOpportunity] = {}
    for o in valid:
        top = best.get((o.scene_number, o.category))
        if top is None or o.fit_score > top.fit_score:
            best[(o.scene_number, o.category)] = o
    kept = [o for o in valid if best[(o.scene_number, o.category)] is o]
    return analyses, kept, len(answer.opportunities) - len(kept)


def detect_opportunities(scenes: list[Scene], *, client: ModelClient | None = None) -> Detection:
    """One Gemini Flash call per batch of up to 4 scenes, the batches in parallel. Unsafe
    scenes get no spot; spots outside their batch, off the category list or quoting lines
    that are not in their scene are dropped and counted. A risky spot in a safe scene is kept
    with their flag. A batch that still fails after a retry makes its scenes unsafe (listed in
    `failed_scenes`); only when every batch fails does the call raise. Spots are sorted by
    scene, then by fit score, best first."""
    categories = load_categories()
    groups = batches(scenes)
    with ThreadPoolExecutor(max_workers=BATCH_SIZE) as pool:
        results = list(
            pool.map(_detect_batch, groups, [categories] * len(groups), [client] * len(groups))
        )
    analyses = [a for scene_list, _, _ in results for a in scene_list]
    failed = tuple(a.scene_number for a in analyses if a.safety_reason == FAILED_REASON)
    if groups and len(failed) == len(analyses):
        raise LlmError("Scene detection failed for every batch: try again in a minute")
    spots = [o for _, kept, _ in results for o in kept]
    return Detection(
        scenes=sorted(analyses, key=lambda a: a.scene_number),
        opportunities=sorted(spots, key=lambda o: (o.scene_number, -o.fit_score)),
        dropped=sum(d for _, _, d in results),
        failed_scenes=failed,
    )


# --- Slot prices -------------------------------------------------------------------------

_TRAILING_NOTE = re.compile(r"\s*\([^()]*\)\s*$")


@dataclass(frozen=True)
class CastReach:
    character: str | None
    median_views_10: int | None


@dataclass(frozen=True)
class PricedOpportunity:
    """A priced spot. The cast check, sponsor match and rewrite steps (#26) fill the rest."""

    opportunity: SceneOpportunity
    value_eur: float
    cast_median_views: int | None
    blocked_brands: list[BlockedBrand] = field(default_factory=list[BlockedBrand])
    suggested_brands: list[SuggestedBrand] = field(default_factory=list[SuggestedBrand])
    rewrite: SceneRewrite | None = None


def load_cast_reach(
    conn: sqlite3.Connection, org_id: int, cast: list[CastMemberInput]
) -> list[CastReach]:
    """Each cast member's character and median views. A creator outside the organization
    raises `ValueError` naming it."""
    reach: list[CastReach] = []
    for member in cast:
        row = conn.execute(
            "SELECT median_views_10 FROM creators WHERE id = ? AND org_id = ?",
            (member.creator_id, org_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown creator: {member.creator_id}")
        reach.append(CastReach(member.character, row["median_views_10"]))
    return reach


def character_key(name: str) -> str:
    """A character name for matching: no trailing "(CONT'D)" or "(V.O.)", case and accents
    folded."""
    while (stripped := _TRAILING_NOTE.sub("", name)) != name:
        name = stripped
    return fold(name)


def cast_views(character: str | None, cast: Sequence[CastReach]) -> int | None:
    """The median views of the creator cast as `character`; failing that, the most views in
    the cast; with no views known, None (cast reach factor 1.0)."""
    known = [c for c in cast if c.median_views_10 is not None]
    if character is not None:
        wanted = character_key(character)
        for member in known:
            if member.character is not None and character_key(member.character) == wanted:
                return member.median_views_10
    return max((c.median_views_10 for c in known if c.median_views_10 is not None), default=None)


def price_opportunities(
    opportunities: list[SceneOpportunity], production_type: ProductionType, cast: list[CastReach]
) -> list[PricedOpportunity]:
    """Every spot, flagged ones included, priced by `pricing.slot_price`: base for the
    production type × integration multiplier × the cast reach factor of its character."""
    priced: list[PricedOpportunity] = []
    for opportunity in opportunities:
        views = cast_views(opportunity.character, cast)
        priced.append(
            PricedOpportunity(
                opportunity=opportunity,
                value_eur=slot_price(production_type, opportunity.integration_level, views),
                cast_median_views=views,
            )
        )
    return priced


# --- Cast conflicts ----------------------------------------------------------------------

AFFINITY_WINDOW_DAYS = 180


@dataclass(frozen=True)
class AffinityBrand:
    """A brand the cast was paid by recently: its catalog name (else the ledger spelling),
    why, and the newest such post."""

    brand: str
    reason: str
    exposure: Exposure


@dataclass(frozen=True)
class CastConflicts:
    """`blocked`: category → the rival brands the cast blocks there, one entry per brand with
    the newest post as evidence. `affinity`: folded brand → the cast's newest paid post for
    it. `incumbents`: category → the brands whose deals cause the blocks."""

    blocked: dict[str, list[BlockedBrand]] = field(default_factory=dict[str, list[BlockedBrand]])
    affinity: dict[str, AffinityBrand] = field(default_factory=dict[str, AffinityBrand])
    incumbents: dict[str, list[str]] = field(default_factory=dict[str, list[str]])


def _ago(days: int) -> str:
    return "today" if days == 0 else "1 day ago" if days == 1 else f"{days} days ago"


def _rivals(incumbent: Sponsor, sponsors: Sequence[Sponsor]) -> list[tuple[str, Sponsor | None]]:
    """The incumbent's competitors (catalog names and entries where known) and every catalog
    brand that lists the incumbent as a competitor; never the incumbent itself."""
    own = {brand_key(n) for n in (incumbent.brand, *incumbent.name_variants)}
    found: list[tuple[str, Sponsor | None]] = []
    for competitor in incumbent.competitors:
        known = match_sponsor(sponsors, competitor)
        found.append((known.brand if known else competitor.strip(), known))
    for sponsor in sponsors:
        if any(brand_key(c) in own for c in sponsor.competitors):
            found.append((sponsor.brand, sponsor))
    seen: set[str] = set()
    rivals: list[tuple[str, Sponsor | None]] = []
    for name, known in found:
        key = brand_key(name)
        if key and key not in own and key not in seen:
            seen.add(key)
            rivals.append((name, known))
    return rivals


def cast_conflict_check(
    conn: sqlite3.Connection,
    org_id: int,
    creator_ids: Sequence[int],
    today: date,
    media_base: str,
    sponsors: Sequence[Sponsor] | None = None,
) -> CastConflicts:
    """The cast's paid posts, read in one query (newest first): a post inside its brand's
    cooldown blocks the brand's rivals in the brand's catalog category, with the post as
    evidence; a post in the last `AFFINITY_WINDOW_DAYS` makes the brand an affinity brand. A
    brand outside the catalog blocks nothing (its rivals are unknown)."""
    result = CastConflicts()
    ids = sorted(set(creator_ids))
    if not ids:
        return result
    catalog = (
        list(sponsors) if sponsors is not None else list_sponsors(conn, org_id, with_roster=False)
    )
    marks = ", ".join("?" * len(ids))
    rows = conn.execute(
        EXPOSURE_SELECT + f" WHERE c.org_id = ? AND b.creator_id IN ({marks})"
        " AND b.exposure_type = 'paid_ad' ORDER BY b.posted_at DESC, b.id DESC",
        (org_id, *ids),
    ).fetchall()
    for row in rows:
        exposure = exposure_from_row(row, media_base)
        age = age_days(exposure.posted_at, today)
        incumbent = match_sponsor(catalog, exposure.brand)
        name = incumbent.brand if incumbent else exposure.brand.strip()
        if age <= AFFINITY_WINDOW_DAYS and fold(name) not in result.affinity:
            result.affinity[fold(name)] = AffinityBrand(
                brand=name,
                reason=f"Paid {name} post by {exposure.creator_name} {_ago(age)}",
                exposure=exposure,
            )
        if incumbent is None:
            continue
        # A rival is blocked for the stricter of the two brands' cooldowns, as `severity` does.
        active = [
            (rival, cooldown)
            for rival, known in _rivals(incumbent, catalog)
            if age
            <= (
                cooldown := max(
                    incumbent.cooldown_days, known.cooldown_days if known else DEFAULT_COOLDOWN_DAYS
                )
            )
        ]
        if age > incumbent.cooldown_days and not active:
            continue
        category = incumbent.category
        incumbents = result.incumbents.setdefault(category, [])
        if incumbent.brand not in incumbents:
            incumbents.append(incumbent.brand)
        blocked = result.blocked.setdefault(category, [])
        taken = {brand_key(b.brand) for b in blocked}
        for rival, cooldown in active:
            if brand_key(rival) in taken:
                continue
            blocked.append(
                BlockedBrand(
                    brand=rival,
                    reason=(
                        f"{exposure.creator_name} posted a paid {incumbent.brand} ad {_ago(age)},"
                        f" inside the {cooldown}-day cooldown"
                    ),
                    exposure=exposure,
                )
            )
    return result


# --- Sponsor match -----------------------------------------------------------------------

SPONSORS_PER_SLOT = 3
TIER_ORDER: dict[BudgetTier, int] = {"high": 0, "mid": 1, "low": 2}


def sponsor_match(
    category: str,
    sponsors: Sequence[Sponsor],
    conflicts: CastConflicts,
    limit: int = SPONSORS_PER_SLOT,
) -> list[SuggestedBrand]:
    """Up to `limit` catalog brands of `category` that the cast does not block: brands the
    cast was recently paid by first, then by budget tier (high first), then by name."""
    blocked = {fold(b.brand) for b in conflicts.blocked.get(category, [])}
    candidates = [s for s in sponsors if s.category == category and fold(s.brand) not in blocked]

    def rank(sponsor: Sponsor) -> tuple[int, int, str]:
        affinity = fold(sponsor.brand) in conflicts.affinity
        return (0 if affinity else 1, TIER_ORDER[sponsor.budget_tier], fold(sponsor.brand))

    suggested: list[SuggestedBrand] = []
    for sponsor in sorted(candidates, key=rank)[:limit]:
        affinity = conflicts.affinity.get(fold(sponsor.brand))
        reason = (
            f"{affinity.reason}; High-Conversion Sponsor Match"
            if affinity
            else f"{category} sponsor, {sponsor.budget_tier} budget"
        )
        suggested.append(
            SuggestedBrand(brand=sponsor.brand, reason=reason, is_affinity=affinity is not None)
        )
    return suggested


# --- Rewrites ----------------------------------------------------------------------------

REWRITE_WORKERS = 8
_CAPS = "A-ZĂÂÎȘȚŞŢÀ-ÖØ-Þ"
SPEAKER_RE = re.compile(rf"^\s*(?P<name>[{_CAPS}][{_CAPS} .'\-]*?)\s*(?:\([^()]*\))?\s*$")
"""A speaker cue: a whole line of a name in capitals (Romanian diacritics included), with at
most one trailing parenthetical such as (CONT'D) or (V.O.)."""


def speakers(lines: Sequence[str]) -> list[str]:
    """The speaker cue names of `lines`, in order, without their parenthetical."""
    return [m.group("name") for line in lines if (m := SPEAKER_RE.match(line))]


def _is_subsequence(wanted: Sequence[str], within: Sequence[str]) -> bool:
    rest = iter(within)
    return all(any(name == other for other in rest) for name in wanted)


_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*|€|%|\b(?:lei|ron|eur|euro|euros)\b", re.IGNORECASE)


def _figures(lines: Sequence[str]) -> set[str]:
    """The numbers and currency marks in `lines`, lower-cased."""
    return {m.group(0).lower() for line in lines for m in _NUMBER_RE.finditer(line)}


def rewrite_problem(rewrite: SceneRewrite, scene: Scene, source_lines: Sequence[str]) -> str | None:
    """Why `rewrite` is not acceptable for the slot whose lines are `source_lines`, else None.
    The original lines must be the slot's own lines, in order (speaker cues aside, which must
    be in the scene), and every slot line must be covered; the original's speaker cues are
    kept, in order, in the subtle and the hero lines; the new lines add no number or currency
    that the original lacks."""
    haystack = normalize_match(f"{scene.heading}\n{scene.text}")
    lines = [normalize_match(line) for line in rewrite.original_lines]
    if not lines or not all(line and line in haystack for line in lines):
        return "the original lines are not in the scene"
    slot = [normalize_match(line) for line in source_lines]
    slot = [line for line in slot if line]
    joined = " ".join(slot)
    at = 0
    spoken: list[str] = []
    for original, line in zip(rewrite.original_lines, lines, strict=True):
        if SPEAKER_RE.match(original):
            continue
        at = joined.find(line, at)
        if at < 0:
            return "the original lines are not the slot's lines"
        at += len(line)
        spoken.append(line)
    cues = [normalize_match(c) for c in speakers(source_lines)]
    body = " ".join(spoken)
    if not spoken or not all(line in body for line in slot if line not in cues):
        return "the original lines do not cover the slot's lines"
    wanted = speakers(rewrite.original_lines)
    if not (
        _is_subsequence(wanted, speakers(rewrite.subtle_lines))
        and _is_subsequence(wanted, speakers(rewrite.hero_lines))
    ):
        return "a speaker was dropped or renamed"
    if _figures([*rewrite.subtle_lines, *rewrite.hero_lines]) - _figures(rewrite.original_lines):
        return "the rewrite adds a number or a price"
    return None


def valid_rewrite(rewrite: SceneRewrite, scene: Scene, source_lines: Sequence[str]) -> bool:
    return rewrite_problem(rewrite, scene, source_lines) is None


@dataclass(frozen=True)
class RewriteJob:
    """One slot's rewrite: `key` is the caller's slot index; `brand` its top sponsor."""

    key: int
    scene: Scene
    opportunity: SceneOpportunity
    brand: SuggestedBrand | None


def rewrite_text(job: RewriteJob) -> str:
    lines = "\n".join(job.opportunity.source_lines)
    return (
        f"SCENE {job.scene.scene_number}: {job.scene.heading}\n{job.scene.text}"
        f"\n\nLINES TO REWRITE:\n{lines}"
    )


def _rewrite(job: RewriteJob, client: ModelClient | None) -> SceneRewrite | None:
    if job.brand is None or job.opportunity.safety_flag:
        return None

    def check(answer: SceneRewrite) -> None:
        if problem := rewrite_problem(answer, job.scene, job.opportunity.source_lines):
            raise ValueError(problem)

    try:
        answer = call_llm(
            "scene_rewrite",
            rewrite_text(job),
            SceneRewrite,
            "strong",
            client=client,
            variables={"brand": job.brand.brand, "category": job.opportunity.category},
            check=check,
        )
    except (LlmError, CacheMissError) as error:  # one slot without a rewrite, not a failed run
        logger.warning("Rewrite of slot %s failed: %s", job.key, error)
        return None
    return answer


def generate_rewrites(
    jobs: Sequence[RewriteJob], *, client: ModelClient | None = None
) -> dict[int, SceneRewrite | None]:
    """A Subtle / Hero rewrite per job from the strong model, the calls in parallel. A job
    with no brand or with a flagged spot gets None without a call; so does a failed call or a
    rewrite that changes the original lines or drops a speaker."""
    if not jobs:
        return {}
    with ThreadPoolExecutor(max_workers=REWRITE_WORKERS) as pool:
        results = list(pool.map(_rewrite, jobs, [client] * len(jobs)))
    return {job.key: result for job, result in zip(jobs, results, strict=True)}


# --- The analyze graph (#25) -------------------------------------------------------------

# A full-length script is ~25 detection batches: far more than the 60 s a brief run gets.
ANALYZE_TIMEOUT_S: float = 300

STEPS = (
    "split_scenes",
    "detect_opportunities",
    "price_slots",
    "cast_conflict_check",
    "sponsor_match",
    "generate_rewrites",
    "place_internal",
    "save_slots",
)


class ProductionState(TypedDict):
    """The run's state. The run starts with `org_id`, `production_id`, `client`, `strong`,
    `today`, `media_base` and `cancelled`; each step adds its own."""

    org_id: int
    production_id: int
    client: ModelClient | None
    strong: ModelClient | None
    today: date
    media_base: str
    cancelled: threading.Event
    refresh_approved: bool
    production_type: ProductionType
    cast: list[CastMemberInput]
    scenes: list[Scene]
    detection: Detection
    priced: list[PricedOpportunity]
    sponsors: list[Sponsor]
    conflicts: CastConflicts
    rewrites_asked: int
    internal: list[InternalSlotDraft] | None
    internal_skipped: str | None
    saved: int
    saved_internal: int


def _split_node(state: ProductionState) -> Update:
    with closing(connect()) as conn:
        found = production_raw(conn, state["org_id"], state["production_id"])
    if found is None:
        raise ValueError(f"Unknown production: {state['production_id']}")
    production, text, cast = found
    scenes = split_scenes(text, client=state["client"])
    production_type = production.type
    detected: ProductionType | None = None
    if production.type_source == "pending" and not split_by_headings(text):
        detected = detect_outline_type(text, client=state["client"])
    if detected is not None:
        # The outline's type is the model's guess until the user sets one (#116).
        with closing(connect()) as conn:
            changed = conn.execute(
                "UPDATE productions SET type = ?, type_source = 'detected'"
                " WHERE id = ? AND type_source = 'pending'",
                (detected, state["production_id"]),
            ).rowcount
            conn.commit()
        if changed:
            production_type = detected
    return {"production_type": production_type, "cast": cast, "scenes": scenes}


def _split_detail(state: ProductionState, update: Update) -> str:
    return f"{len(update['scenes'])} scenes"


def _detect_node(state: ProductionState) -> Update:
    return {"detection": detect_opportunities(state["scenes"], client=state["client"])}


def _detect_detail(state: ProductionState, update: Update) -> str:
    found: Detection = update["detection"]
    failed = set(found.failed_scenes)
    unsafe = sum(1 for s in found.scenes if s.safety_flag and s.scene_number not in failed)
    detail = (
        f"{len(found.opportunities)} opportunities · {unsafe} unsafe scenes"
        f" · {found.dropped} dropped"
    )
    return f"{detail} · {len(failed)} scenes not checked" if failed else detail


def _price_node(state: ProductionState) -> Update:
    with closing(connect()) as conn:
        reach = load_cast_reach(conn, state["org_id"], state["cast"])
    spots = state["detection"].opportunities
    return {"priced": price_opportunities(spots, state["production_type"], reach)}


def _price_detail(state: ProductionState, update: Update) -> str:
    return f"{len(update['priced'])} slots priced"


def _conflicts_node(state: ProductionState) -> Update:
    with closing(connect()) as conn:
        sponsors = list_sponsors(conn, state["org_id"], with_roster=False)
        conflicts = cast_conflict_check(
            conn,
            state["org_id"],
            [m.creator_id for m in state["cast"]],
            state["today"],
            state["media_base"],
            sponsors,
        )
    priced = [
        replace(p, blocked_brands=conflicts.blocked.get(p.opportunity.category, []))
        for p in state["priced"]
    ]
    return {"sponsors": sponsors, "conflicts": conflicts, "priced": priced}


def _conflicts_detail(state: ProductionState, update: Update) -> str:
    conflicts: CastConflicts = update["conflicts"]
    if not conflicts.blocked:
        return "No cast conflicts"
    parts = [
        f"{', '.join(b.brand for b in blocked)} blocked in {category}"
        for category, blocked in conflicts.blocked.items()
    ]
    count = sum(len(names) for names in conflicts.incumbents.values())
    return f"{count} conflict{'' if count == 1 else 's'}: {'; '.join(parts)}"


def _sponsor_node(state: ProductionState) -> Update:
    priced = [
        replace(
            p,
            suggested_brands=sponsor_match(
                p.opportunity.category, state["sponsors"], state["conflicts"]
            ),
        )
        for p in state["priced"]
    ]
    return {"priced": priced}


def _sponsor_detail(state: ProductionState, update: Update) -> str:
    priced: list[PricedOpportunity] = update["priced"]
    brands = {s.brand for p in priced for s in p.suggested_brands}
    return f"{len(brands)} sponsors for {len(priced)} slots"


def _rewrite_jobs(state: ProductionState) -> list[RewriteJob]:
    scenes = {s.scene_number: s for s in state["scenes"]}
    return [
        RewriteJob(
            key=i,
            scene=scenes[p.opportunity.scene_number],
            opportunity=p.opportunity,
            brand=p.suggested_brands[0] if p.suggested_brands else None,
        )
        for i, p in enumerate(state["priced"])
        if p.opportunity.scene_number in scenes
    ]


def _rewrite_node(state: ProductionState) -> Update:
    jobs = _rewrite_jobs(state)
    rewrites = generate_rewrites(jobs, client=state["strong"])
    asked = sum(1 for j in jobs if j.brand is not None and not j.opportunity.safety_flag)
    priced = [replace(p, rewrite=rewrites.get(i)) for i, p in enumerate(state["priced"])]
    return {"priced": priced, "rewrites_asked": asked}


def _rewrite_detail(state: ProductionState, update: Update) -> str:
    done = sum(1 for p in update["priced"] if p.rewrite is not None)
    rejected = update["rewrites_asked"] - done
    return f"{done} rewrite{'' if done == 1 else 's'}, {rejected} rejected"


class PartialAnalysis(Exception):
    """Some batches of the detection failed: what could be saved was saved."""


PARTIAL_MARK = "Saved, but"
"""How the save step's error starts when the slots were saved but some scenes not checked."""


def is_partial(event: RunEvent) -> bool:
    """The last step's error after a save: the run is usable, with a warning."""
    return (
        event.step == STEPS[-1]
        and event.status == "error"
        and event.detail.startswith(PARTIAL_MARK)
    )


def _place_node(state: ProductionState) -> Update:
    """The org's own assets (#138: from the database) placed in the safe scenes (#27). A
    failed placement call places none and says so in the step detail: the sponsor slots are
    still saved, and the internal slots of an earlier analysis are kept."""
    with closing(connect()) as conn:
        assets = list_assets(conn, state["org_id"])
    safe = [s for s in state["detection"].scenes if not s.safety_flag]
    try:
        drafts = place_internal_assets(assets, safe, client=state["client"])
    except (LlmError, CacheMissError, ValueError) as error:
        return {"internal": None, "internal_skipped": str(error) or type(error).__name__}
    return {"internal": drafts, "internal_skipped": None}


def _place_detail(state: ProductionState, update: Update) -> str:
    skipped: str | None = update["internal_skipped"]
    if skipped:
        return f"internal slots skipped: {skipped}"
    return f"{len(update['internal'])} internal slots placed"


def _save_node(state: ProductionState) -> Update:
    if state["cancelled"].is_set():
        raise RuntimeError("The run ended before the slots were saved")
    internal = state.get("internal")
    with closing(connect()) as conn:
        detection = state["detection"]
        save_analysis(
            conn,
            state["production_id"],
            detection.scenes,
            state["priced"],
            detection.failed_scenes,
            internal,
            refresh_approved=state.get("refresh_approved", False),
        )
    if detection.failed_scenes:  # saved, but not complete: the run does not end as `done`
        numbers = ", ".join(str(n) for n in detection.failed_scenes)
        raise PartialAnalysis(
            f"{PARTIAL_MARK} the safety check failed for scenes {numbers}. Their earlier slots were"
            " kept and none were added: run the analysis again"
        )
    return {"saved": len(state["priced"]), "saved_internal": len(internal or [])}


def _save_detail(state: ProductionState, update: Update) -> str:
    internal = update.get("saved_internal", 0)
    extra = f" · {internal} internal" if internal else ""
    return f"{update['saved']} slots saved for review{extra}"


def build_production_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """split_scenes → detect_opportunities → price_slots → cast_conflict_check →
    sponsor_match → generate_rewrites → place_internal → save_slots. No checkpointer."""
    graph = StateGraph(ProductionState)
    nodes = [
        step("split_scenes", _split_node, _split_detail),
        step("detect_opportunities", _detect_node, _detect_detail),
        step("price_slots", _price_node, _price_detail),
        step("cast_conflict_check", _conflicts_node, _conflicts_detail),
        step("sponsor_match", _sponsor_node, _sponsor_detail),
        step("generate_rewrites", _rewrite_node, _rewrite_detail),
        step("place_internal", _place_node, _place_detail),
        step("save_slots", _save_node, _save_detail),
    ]
    for name, node in zip(STEPS, nodes, strict=True):
        graph.add_node(name, node)  # pyright: ignore[reportUnknownMemberType]
    graph.add_edge(START, STEPS[0])
    for before, after in itertools.pairwise(STEPS):
        graph.add_edge(before, after)
    graph.add_edge(STEPS[-1], END)
    return graph.compile()  # pyright: ignore[reportUnknownMemberType]


async def run_analyze(
    org_id: int,
    production_id: int,
    *,
    client: ModelClient | None,
    strong: ModelClient | None = None,
    today: date | None = None,
    media_base: str = "/",
    cancelled: threading.Event | None = None,
    refresh_approved: bool = False,
) -> AsyncIterator[ProductionAnalyzeEvent]:
    """The run's events, one running/done pair per step. The final `save_slots` `done` event
    carries the production ID in `result_id` and the saved analysis in `result`. With
    `refresh_approved` (a cast or type change, #116) approved slots are updated too, and go
    back to draft when their price or sponsors changed."""
    stop = cancelled or threading.Event()
    state: dict[str, Any] = {
        "org_id": org_id,
        "production_id": production_id,
        "client": client,
        "strong": strong,
        "today": today or date.today(),
        "media_base": media_base,
        "cancelled": stop,
        "refresh_approved": refresh_approved,
    }
    async for event in stream_events(
        build_production_graph(), state, stop, timeout_s=ANALYZE_TIMEOUT_S
    ):
        out = ProductionAnalyzeEvent.model_validate(event.model_dump())
        if event.step == STEPS[-1] and event.status == "done":
            try:
                with closing(connect()) as conn:
                    out.result = get_analysis(conn, org_id, production_id, media_base)
            except Exception as error:  # the slots are saved; reading them back failed
                detail = str(error) or type(error).__name__
                yield ProductionAnalyzeEvent(step=event.step, status="error", detail=detail)
                return
            out.result_id = production_id
        yield out
