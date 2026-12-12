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
from app.services.llm import ClaudeClient, LlmError, call_llm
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
        source_lines=ORIGINAL[1:],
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
    assert user.endswith("LINES TO REWRITE:\n" + "\n".join(ORIGINAL[1:]))
    assert speakers(answer.subtle_lines) == speakers(answer.hero_lines) == ["TUDOR"]


def test_rewrite_rejected_when_original_not_in_scene() -> None:
    fake = FakeClaude({"Wolt": rewrite(original=["ANDA", "Mergem la mare cu BMW-ul."])})

    result = generate_rewrites([RewriteJob(0, scene_one(), spot(), brand("Wolt"))], client=fake)

    assert result == {0: None}


def test_rewrite_rejected_when_speaker_dropped() -> None:
    scene = scene_one()
    no_cue = rewrite(hero=["Frigiderul are un muștar.", "Am comandat din Wolt."])
    assert not valid_rewrite(no_cue, scene, ORIGINAL[1:])
    renamed = rewrite(subtle=["TUDOR'S FRIEND", "Am comandat mic dejun."])
    assert not valid_rewrite(renamed, scene, ORIGINAL[1:])
    contd = rewrite(subtle=["TUDOR (CONT'D)", "Am comandat mic dejun."])
    assert valid_rewrite(contd, scene, ORIGINAL[1:])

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
    assert valid_rewrite(wrapped, scene, ORIGINAL[1:])
    across = rewrite(
        original=["TUDOR", "ANDA (22) doarme pe canapea cu laptopul pe piept. TUDOR (23) intră"]
    )
    assert valid_rewrite(across, scene, across.original_lines[1:])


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


def test_rewrite_rejected_when_it_touches_lines_outside_the_slot() -> None:
    """I2: the lines are in the scene but not the slot's: rejected, and not cached."""
    scene = scene_one()
    outside = rewrite(original=["TUDOR", "Frigiderul are un muștar și o speranță."])
    assert not valid_rewrite(outside, scene, ["Am comandat mic dejun din aplicație."])
    cue_only = rewrite(original=["TUDOR"])
    assert not valid_rewrite(cue_only, scene, ORIGINAL[1:])
    partial = rewrite(original=["TUDOR", "Am comandat mic dejun din aplicație."])
    assert not valid_rewrite(partial, scene, ORIGINAL[1:])  # a slot line is left out
    fake = FakeClaude({"Wolt": outside})
    slot = spot().model_copy(update={"source_lines": ["Am comandat mic dejun din aplicație."]})
    assert generate_rewrites([RewriteJob(0, scene, slot, brand("Wolt"))], client=fake) == {0: None}


def test_rewrite_rejected_when_it_adds_a_price() -> None:
    """S3: a digit, a euro sign or a price word that the original lacks is rejected."""
    scene = scene_one()
    for hero in (
        ["TUDOR", "Comandă pe Wolt, livrare gratuită peste 50 de lei!"],
        ["TUDOR", "Am comandat de la Wolt cu 20%."],
        ["TUDOR", "Wolt costă doar un euro."],
        ["TUDOR", "Am plătit în €."],
    ):
        bad = rewrite(hero=hero)
        assert not valid_rewrite(bad, scene, ORIGINAL[1:]), hero
    assert valid_rewrite(rewrite(), scene, ORIGINAL[1:])


def test_rejected_rewrite_is_retried_and_never_cached() -> None:
    """I4: a failing answer gets the one retry; only the accepted answer is cached."""
    good = rewrite()
    bad = rewrite(hero=["TUDOR", "Comandă pe Wolt, 50 de lei!"])

    class Flaky:
        model_id = "flaky"

        def __init__(self, answers: list[SceneRewrite]) -> None:
            self.answers = answers
            self.calls = 0

        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            self.calls += 1
            return self.answers.pop(0).model_dump_json()

    job = RewriteJob(0, scene_one(), spot(), brand("Wolt"))
    retried = Flaky([bad, good])
    assert generate_rewrites([job], client=retried) == {0: good}
    assert retried.calls == 2
    again = Flaky([])
    assert generate_rewrites([job], client=again) == {0: good}  # from the cache
    assert again.calls == 0

    stuck = Flaky([bad, bad])
    other = RewriteJob(1, scene_one(), spot(), brand("Glovo"))
    assert generate_rewrites([other], client=stuck) == {1: None}
    later = Flaky([good])
    assert generate_rewrites([other], client=later) == {1: good}  # the bad answer was not cached


def test_old_cached_bad_rewrite_is_asked_again() -> None:
    """I4: an answer cached before `check` existed is not replayed when it fails the check."""

    class One:
        model_id = "one"

        def __init__(self, answer: SceneRewrite) -> None:
            self.answer = answer

        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            return self.answer.model_dump_json()

    bad, good = rewrite(hero=["TUDOR", "50 de lei!"]), rewrite()
    variables = {"brand": "Wolt", "category": "c"}
    first = call_llm("scene_rewrite", "u", SceneRewrite, client=One(bad), variables=variables)
    assert first == bad  # no check: cached

    def check(answer: SceneRewrite) -> None:
        if answer == bad:
            raise ValueError("bad")

    got = call_llm(
        "scene_rewrite", "u", SceneRewrite, client=One(good), variables=variables, check=check
    )
    assert got == good


def test_missing_anthropic_key_leaves_slots_without_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """I1: the SDK raises a TypeError at send time without a key; no rewrite, no failed run."""
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    job = RewriteJob(0, scene_one(), spot(), brand("Wolt"))
    assert generate_rewrites([job], client=ClaudeClient("claude-test")) == {0: None}


def test_demo_cache_miss_leaves_that_slot_without_rewrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S1: DEMO_MODE with an uncached rewrite is no rewrite, not a failed analysis."""
    monkeypatch.setenv("DEMO_MODE", "1")
    fake = FakeClaude({"Wolt": rewrite()})
    job = RewriteJob(0, scene_one(), spot(), brand("Wolt"))
    assert generate_rewrites([job], client=fake) == {0: None}
    assert fake.calls == []
