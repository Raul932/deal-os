import threading
from pathlib import Path

import pytest

from app.graphs.production import (
    RewriteJob,
    generate_rewrites,
    speakers,
    valid_rewrite,
)
from app.models.schemas import Scene, SceneOpportunity, SceneRewrite, SuggestedBrand
from app.services.cache import JsonValue
from app.services.llm import LlmError
from app.services.scenes import split_by_headings

SCRIPT_A = Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt"
ORIGINAL = [
    "TUDOR",
    "Frigiderul are un muștar și o speranță.",
    "Am comandat mic dejun din aplicație.",
]


@pytest.fixture(autouse=True)
def no_disk_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Each test gets its own LLM cache."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def scene_one() -> Scene:
    return split_by_headings(SCRIPT_A.read_text(encoding="utf-8"))[0]


def spot(*, flagged: bool = False) -> SceneOpportunity:
    return SceneOpportunity(
        scene_number=1,
        source_lines=["Am comandat mic dejun din aplicație."],
        category="food_delivery",
        integration_level="hero",
        character="TUDOR",
        fit_score=9,
        fit_reason="A food order already drives the scene",
        safety_flag=flagged,
        safety_reason="risky" if flagged else None,
    )


def brand(name: str) -> SuggestedBrand:
    return SuggestedBrand(brand=name, reason="r", is_affinity=False)


def rewrite(
    original: list[str] | None = None,
    subtle: list[str] | None = None,
    hero: list[str] | None = None,
) -> SceneRewrite:
    return SceneRewrite(
        original_lines=original or ORIGINAL,
        subtle_lines=subtle
        or ["TUDOR", "Frigiderul are un muștar și o speranță.", "Am comandat mic dejun."],
        hero_lines=hero
        or ["TUDOR", "Frigiderul are un muștar și o speranță.", "Am comandat mic dejun din Wolt."],
    )


class FakeClaude:
    """Answers per brand named in the system prompt; raises for brands in `failing`."""

    def __init__(self, answers: dict[str, SceneRewrite], failing: set[str] | None = None) -> None:
        self.answers = answers
        self.failing = failing or set()
        self.calls: list[tuple[str, str]] = []
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return "fake-claude"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        with self._lock:
            self.calls.append((system, user))
        for name in self.failing:
            if name in system:
                raise LlmError("Claude returned 500")
        for name, answer in self.answers.items():
            if name in system:
                return answer.model_dump_json()
        raise AssertionError("no answer for this brand")


def test_rewrite_accepted_keeps_speakers() -> None:
    answer = rewrite()
    fake = FakeClaude({"Wolt": answer})

    result = generate_rewrites([RewriteJob(0, scene_one(), spot(), brand("Wolt"))], client=fake)

    assert result == {0: answer}
    system, user = fake.calls[0]
    assert "Wolt" in system and "food_delivery" in system
    assert user.startswith("SCENE 1: ")
    assert user.endswith("LINES TO REWRITE:\nAm comandat mic dejun din aplicație.")
    assert speakers(answer.subtle_lines) == speakers(answer.hero_lines) == ["TUDOR"]


def test_rewrite_rejected_when_original_not_in_scene() -> None:
    fake = FakeClaude({"Wolt": rewrite(original=["ANDA", "Mergem la mare cu BMW-ul."])})

    result = generate_rewrites([RewriteJob(0, scene_one(), spot(), brand("Wolt"))], client=fake)

    assert result == {0: None}


def test_rewrite_rejected_when_speaker_dropped() -> None:
    scene = scene_one()
    no_cue = rewrite(hero=["Frigiderul are un muștar.", "Am comandat din Wolt."])
    assert not valid_rewrite(no_cue, scene)
    renamed = rewrite(subtle=["TUDOR'S FRIEND", "Am comandat mic dejun."])
    assert not valid_rewrite(renamed, scene)
    contd = rewrite(subtle=["TUDOR (CONT'D)", "Am comandat mic dejun."])
    assert valid_rewrite(contd, scene)

    fake = FakeClaude({"Wolt": no_cue})
    assert generate_rewrites([RewriteJob(0, scene, spot(), brand("Wolt"))], client=fake) == {
        0: None
    }


def test_rewrite_skips_flagged_and_unsponsored() -> None:
    fake = FakeClaude({})
    jobs = [
        RewriteJob(0, scene_one(), spot(flagged=True), brand("Wolt")),
        RewriteJob(1, scene_one(), spot(), None),
    ]

    assert generate_rewrites(jobs, client=fake) == {0: None, 1: None}
    assert fake.calls == []


def test_rewrite_failure_is_per_slot() -> None:
    answer = rewrite(hero=["TUDOR", "Frigiderul e gol.", "Am comandat de pe Glovo."])
    fake = FakeClaude({"Glovo": answer}, failing={"Wolt"})
    jobs = [
        RewriteJob(0, scene_one(), spot(), brand("Wolt")),
        RewriteJob(1, scene_one(), spot(), brand("Glovo")),
    ]

    assert generate_rewrites(jobs, client=fake) == {0: None, 1: answer}


def test_valid_rewrite_collapses_whitespace() -> None:
    scene = scene_one()
    wrapped = rewrite(
        original=[
            "TUDOR",
            "Frigiderul are un muștar și o speranță.   Am comandat mic dejun din aplicație.",
        ]
    )
    assert valid_rewrite(wrapped, scene)
    across = rewrite(
        original=["TUDOR", "ANDA (22) doarme pe canapea cu laptopul pe piept. TUDOR (23) intră"]
    )
    assert valid_rewrite(across, scene)


def test_speakers_reads_cue_lines_only() -> None:
    lines = [
        "ANDA",
        "(fără să deschidă ochii)",
        "Dacă nu arde blocul.",
        "CURIER (V.O.)",
        "TUDOR (CONT'D)",
        "Ok.",
    ]
    assert speakers(lines) == ["ANDA", "CURIER", "TUDOR"]
    assert speakers(["Ăsta e un rând.", "Ok, TUDOR."]) == []
    assert speakers(["ȘTEFĂNIȚĂ"]) == ["ȘTEFĂNIȚĂ"]
