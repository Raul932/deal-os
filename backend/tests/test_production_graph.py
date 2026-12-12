import json
from pathlib import Path

import pytest

from app.graphs.production import split_scenes
from app.services.cache import JsonValue
from app.services.llm import LlmValidationError

SCRIPTS = Path(__file__).parent / "fixtures" / "scripts"
SCRIPT_A = (SCRIPTS / "script_a.txt").read_text(encoding="utf-8")
SCRIPT_B = (SCRIPTS / "script_b.txt").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def tmp_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM answers are cached under `DATA_DIR`: keep them out of the real data folder."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


class FakeClient:
    """Answers every call with `answer(user)` and records the calls."""

    def __init__(self, answer: str | None = None) -> None:
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append((system, user))
        if self.answer is None:
            raise AssertionError("no LLM call expected")
        return self.answer


def segments(numbers: list[int]) -> str:
    return json.dumps(
        {
            "scenes": [
                {"scene_number": n, "heading": f"SEGMENT {n} — X", "text": f"Body {n}."}
                for n in numbers
            ]
        }
    )


# --- split_scenes -------------------------------------------------------------------------


def test_split_scenes_screenplay_makes_no_llm_call() -> None:
    fake = FakeClient()
    scenes = split_scenes(SCRIPT_A, client=fake)
    assert len(scenes) == 7
    assert fake.calls == []


def test_split_scenes_outline_uses_scene_list() -> None:
    fake = FakeClient(segments([2, 1, 3, 4, 5, 6]))
    scenes = split_scenes(SCRIPT_B, client=fake)
    assert [s.scene_number for s in scenes] == [1, 2, 3, 4, 5, 6]
    assert len(fake.calls) == 1
    system, user = fake.calls[0]
    assert "segment" in system.lower()
    assert user == SCRIPT_B


def test_split_scenes_rejects_duplicate_numbers() -> None:
    with pytest.raises(LlmValidationError):
        split_scenes(SCRIPT_B, client=FakeClient(segments([1, 1])))


def test_split_scenes_rejects_empty_list() -> None:
    with pytest.raises(LlmValidationError):
        split_scenes(SCRIPT_B, client=FakeClient(segments([])))
