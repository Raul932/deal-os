"""Production graph steps: a script becomes scenes, each scene gets a safety verdict, and the
safe scenes give validated placement opportunities, priced by integration level and the cast's
reach. The analyze graph (#25) runs them as LangGraph steps and saves the slots for review."""

import itertools
import re
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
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
    CastMemberInput,
    ProductionAnalyzeEvent,
    ProductionType,
    Scene,
    SceneAnalysis,
    SceneOpportunity,
)
from app.services.cache import CacheMissError
from app.services.internal_assets import InternalSlotDraft, place_internal_assets
from app.services.llm import LlmError, LlmValidationError, ModelClient, call_llm
from app.services.orgs import fold, get_org
from app.services.pricing import slot_price
from app.services.productions import production_raw
from app.services.scenes import normalize_match, split_by_headings
from app.services.slots import get_analysis, save_analysis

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
    for attempt in range(1, BATCH_TRIES + 1):
        try:
            return call_llm(
                "scene_opportunities",
                batch_text(batch),
                _batch_schema([s.scene_number for s in batch]),
                client=client,
                variables={"categories": ", ".join(categories)},
            )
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
    kept = [o for o in answer.opportunities if _is_valid(o, safe.get(o.scene_number), categories)]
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
    opportunity: SceneOpportunity
    value_eur: float
    cast_median_views: int | None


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


# --- The analyze graph (#25) -------------------------------------------------------------

STEPS = ("split_scenes", "detect_opportunities", "price_slots", "place_internal", "save_slots")


class ProductionState(TypedDict):
    """The run's state. The run starts with `org_id`, `production_id`, `client` and
    `cancelled`; each step adds its own."""

    org_id: int
    production_id: int
    client: ModelClient | None
    cancelled: threading.Event
    production_type: ProductionType
    cast: list[CastMemberInput]
    scenes: list[Scene]
    detection: Detection
    priced: list[PricedOpportunity]
    internal: list[InternalSlotDraft]
    internal_skipped: str | None
    saved: int
    saved_internal: int


def _split_node(state: ProductionState) -> Update:
    with closing(connect()) as conn:
        found = production_raw(conn, state["org_id"], state["production_id"])
    if found is None:
        raise ValueError(f"Unknown production: {state['production_id']}")
    production, text, cast = found
    return {
        "production_type": production.type,
        "cast": cast,
        "scenes": split_scenes(text, client=state["client"]),
    }


def _split_detail(state: ProductionState, update: Update) -> str:
    return f"{len(update['scenes'])} scenes"


def _detect_node(state: ProductionState) -> Update:
    return {"detection": detect_opportunities(state["scenes"], client=state["client"])}


def _detect_detail(state: ProductionState, update: Update) -> str:
    found: Detection = update["detection"]
    unsafe = sum(1 for s in found.scenes if s.safety_flag)
    return (
        f"{len(found.opportunities)} opportunities · {unsafe} unsafe scenes"
        f" · {found.dropped} dropped"
    )


def _price_node(state: ProductionState) -> Update:
    with closing(connect()) as conn:
        reach = load_cast_reach(conn, state["org_id"], state["cast"])
    spots = state["detection"].opportunities
    return {"priced": price_opportunities(spots, state["production_type"], reach)}


def _price_detail(state: ProductionState, update: Update) -> str:
    return f"{len(update['priced'])} slots priced"


def _place_node(state: ProductionState) -> Update:
    """The org's own assets placed in the safe scenes. A failed placement call leaves the
    internal slots out and says so in the step detail: the sponsor slots are still saved."""
    with closing(connect()) as conn:
        org = get_org(conn, state["org_id"])
    safe = [s for s in state["detection"].scenes if not s.safety_flag]
    if org is None:
        return {"internal": [], "internal_skipped": None}
    try:
        drafts = place_internal_assets(org.slug, safe, client=state["client"])
    except (LlmError, CacheMissError) as error:
        return {"internal": [], "internal_skipped": str(error) or type(error).__name__}
    return {"internal": drafts, "internal_skipped": None}


def _place_detail(state: ProductionState, update: Update) -> str:
    skipped: str | None = update["internal_skipped"]
    if skipped:
        return f"internal slots skipped: {skipped}"
    return f"{len(update['internal'])} internal slots placed"


def _save_node(state: ProductionState) -> Update:
    if state["cancelled"].is_set():
        raise RuntimeError("The run ended before the slots were saved")
    internal = state.get("internal", [])
    with closing(connect()) as conn:
        save_analysis(
            conn, state["production_id"], state["detection"].scenes, state["priced"], internal
        )
    return {"saved": len(state["priced"]), "saved_internal": len(internal)}


def _save_detail(state: ProductionState, update: Update) -> str:
    internal = update.get("saved_internal", 0)
    extra = f" · {internal} internal" if internal else ""
    return f"{update['saved']} slots saved for review{extra}"


def build_production_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """split_scenes → detect_opportunities → price_slots → place_internal → save_slots.
    No checkpointer."""
    graph = StateGraph(ProductionState)
    nodes = [
        step("split_scenes", _split_node, _split_detail),
        step("detect_opportunities", _detect_node, _detect_detail),
        step("price_slots", _price_node, _price_detail),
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
    media_base: str,
    cancelled: threading.Event | None = None,
) -> AsyncIterator[ProductionAnalyzeEvent]:
    """The run's events, one running/done pair per step. The final `save_slots` `done` event
    carries the production ID in `result_id` and the saved analysis in `result`."""
    stop = cancelled or threading.Event()
    state: dict[str, Any] = {
        "org_id": org_id,
        "production_id": production_id,
        "client": client,
        "cancelled": stop,
    }
    async for event in stream_events(build_production_graph(), state, stop):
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
