"""Production graph steps: a script becomes scenes, each scene gets a safety verdict, and the
safe scenes give validated placement opportunities, priced by integration level and the cast's
reach. Plain functions; #25 wires them into
LangGraph with the analyze endpoint."""

import re
import sqlite3
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, model_validator

from app.config import load_categories
from app.models.schemas import (
    CastMemberInput,
    ProductionType,
    Scene,
    SceneAnalysis,
    SceneList,
    SceneOpportunity,
)
from app.services.llm import ModelClient, call_llm
from app.services.orgs import fold
from app.services.pricing import slot_price
from app.services.scenes import normalize_ws, split_by_headings

BATCH_SIZE = 4


class SegmentSplit(SceneList):
    """`SceneList` as the LLM must answer it: at least one segment, each number once. A
    failure triggers `call_llm`'s one retry."""

    @model_validator(mode="after")
    def _numbers_unique(self) -> Self:
        if not self.scenes:
            raise ValueError("the outline has at least one segment")
        numbers = [s.scene_number for s in self.scenes]
        if len(set(numbers)) != len(numbers):
            raise ValueError("every segment has its own scene_number")
        return self


def split_scenes(text: str, *, client: ModelClient | None = None) -> list[Scene]:
    """Screenplay headings split by regex with no LLM call; text with no heading (an outline
    or a treatment) is split by Gemini Flash. Scenes are sorted by number."""
    scenes = split_by_headings(text)
    if not scenes:
        scenes = call_llm("split_scenes", text, SegmentSplit, client=client).scenes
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


@dataclass(frozen=True)
class Detection:
    scenes: list[SceneAnalysis]
    opportunities: list[SceneOpportunity]
    dropped: int


def batches(scenes: Sequence[Scene], size: int = BATCH_SIZE) -> list[list[Scene]]:
    """Consecutive runs of at most `size` scenes (7 scenes → 4 and 3)."""
    return [list(scenes[i : i + size]) for i in range(0, len(scenes), size)]


def batch_text(scenes: Sequence[Scene]) -> str:
    return "\n\n".join(f"SCENE {s.scene_number}: {s.heading}\n{s.text}" for s in scenes)


def _is_valid(spot: SceneOpportunity, scene: Scene | None, categories: Sequence[str]) -> bool:
    """The spot's scene is in its batch, its category is on the shared list and each of its
    source lines is in the scene, whitespace collapsed on both sides (a wrapped line
    still matches)."""
    if scene is None or spot.category not in categories:
        return False
    haystack = normalize_ws(f"{scene.heading}\n{scene.text}")
    lines = [normalize_ws(line) for line in spot.source_lines]
    return bool(lines) and all(line and line in haystack for line in lines)


def _detect_batch(
    batch: list[Scene], categories: Sequence[str], client: ModelClient | None
) -> tuple[list[SceneAnalysis], list[SceneOpportunity], int]:
    answer = call_llm(
        "scene_opportunities",
        batch_text(batch),
        OpportunityBatch,
        client=client,
        variables={"categories": ", ".join(categories)},
    )
    verdicts = {v.scene_number: v for v in answer.scenes}
    analyses: list[SceneAnalysis] = []
    for scene in batch:
        verdict = verdicts.get(scene.scene_number)  # no verdict: the scene counts as safe
        unsafe = verdict is not None and verdict.safety_flag
        analyses.append(
            SceneAnalysis(
                scene_number=scene.scene_number,
                heading=scene.heading,
                text=scene.text,
                safety_flag=unsafe,
                safety_reason=verdict.safety_reason if unsafe and verdict else None,
            )
        )
    safe = {a.scene_number: s for a, s in zip(analyses, batch, strict=True) if not a.safety_flag}
    kept = [o for o in answer.opportunities if _is_valid(o, safe.get(o.scene_number), categories)]
    return analyses, kept, len(answer.opportunities) - len(kept)


def detect_opportunities(scenes: list[Scene], *, client: ModelClient | None = None) -> Detection:
    """One Gemini Flash call per batch of up to 4 scenes, the batches in parallel. Unsafe
    scenes get no spot; spots outside their batch, off the category list or quoting lines
    that are not in their scene are dropped and counted. A risky spot in a safe scene is kept
    with its flag. Spots are sorted by scene, then by fit score, best first."""
    categories = load_categories()
    groups = batches(scenes)
    with ThreadPoolExecutor(max_workers=BATCH_SIZE) as pool:
        results = list(
            pool.map(_detect_batch, groups, [categories] * len(groups), [client] * len(groups))
        )
    analyses = [a for scene_list, _, _ in results for a in scene_list]
    spots = [o for _, kept, _ in results for o in kept]
    return Detection(
        scenes=sorted(analyses, key=lambda a: a.scene_number),
        opportunities=sorted(spots, key=lambda o: (o.scene_number, -o.fit_score)),
        dropped=sum(d for _, _, d in results),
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
