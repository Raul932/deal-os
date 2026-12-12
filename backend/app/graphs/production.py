"""Production graph steps: a script becomes scenes. Plain functions; #25 wires them into
LangGraph with the analyze endpoint."""

from typing import Self

from pydantic import model_validator

from app.models.schemas import Scene, SceneList
from app.services.llm import ModelClient, call_llm
from app.services.scenes import split_by_headings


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
