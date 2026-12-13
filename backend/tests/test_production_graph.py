import json
import re
import sqlite3
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from app.graphs.production import (
    CastReach,
    SceneSafety,
    SegmentHeadings,
    _batch_schema,  # pyright: ignore[reportPrivateUsage]
    batch_text,
    batches,
    detect_opportunities,
    load_cast_reach,
    load_categories,
    price_opportunities,
    split_scenes,
)
from app.models.schemas import (
    CastMemberInput,
    CreatorCreate,
    Organization,
    ProductionType,
    Scene,
    SceneOpportunity,
)
from app.services.cache import JsonValue
from app.services.llm import LlmError, LlmValidationError, call_llm, load_prompt
from app.services.orgs import add_creator, create_org
from app.services.scenes import split_by_headings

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


B_HEADINGS = [line for line in SCRIPT_B.splitlines() if line.startswith("SEGMENT ")]


def segments(numbers: list[int], headings: list[str] | None = None) -> str:
    """The model's answer: heading lines only, the n-th number with the n-th heading."""
    heads = B_HEADINGS if headings is None else headings
    return json.dumps(
        {
            "segments": [
                {"scene_number": n, "heading": h} for n, h in zip(numbers, heads, strict=False)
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
    fake = FakeClient(segments([1, 2, 3, 4, 5, 6]))
    scenes = split_scenes(SCRIPT_B, client=fake)
    assert [s.scene_number for s in scenes] == [1, 2, 3, 4, 5, 6]
    assert [s.heading for s in scenes] == B_HEADINGS
    assert scenes[0].text.startswith("Gazda prezintă")  # body cut from the script, not the model's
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


def test_split_scenes_cuts_bodies_from_the_script() -> None:
    scenes = split_scenes(SCRIPT_B, client=FakeClient(segments([1, 2, 3, 4, 5, 6])))
    for scene in scenes:
        assert scene.text in SCRIPT_B
        assert "SEGMENT" not in scene.text
    assert "PRIMA DECIZIE" not in scenes[0].text


def test_split_scenes_rejects_heading_not_in_script() -> None:
    fake = FakeClient(segments([1, 2], ["SEGMENT 1 — INTRO (00:00–02:30)", "SEGMENT 2 — INVENTAT"]))
    with pytest.raises(LlmValidationError):
        split_scenes(SCRIPT_B, client=fake)
    assert len(fake.calls) == 2  # one retry


def test_split_scenes_rejects_headings_out_of_order() -> None:
    swapped = [B_HEADINGS[1], B_HEADINGS[0]]
    with pytest.raises(LlmValidationError):
        split_scenes(SCRIPT_B, client=FakeClient(segments([1, 2], swapped)))


# --- detect_opportunities -----------------------------------------------------------------

SCENES_A = split_by_headings(SCRIPT_A)


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.graphs.production.RETRY_DELAY_S", 0.0)


def spot(scene: int, lines: list[str], **extra: object) -> dict[str, object]:
    return {
        "scene_number": scene,
        "source_lines": lines,
        "category": "food_delivery",
        "integration_level": "prop",
        "character": "TUDOR",
        "fit_score": 8,
        "fit_reason": "Keeps the joke.",
        "safety_flag": False,
        "safety_reason": None,
    } | extra


class BatchFake:
    """Answers each batch with a verdict for each of its scenes and the spots planted in it.
    A spot is returned in the batch that holds scene `in_batch` (default: its own scene)."""

    def __init__(
        self,
        spots: list[dict[str, object]],
        unsafe: dict[int, str] | None = None,
        in_batch: dict[int, int] | None = None,
    ) -> None:
        self.spots = spots
        self.unsafe = unsafe or {}
        self.skip: set[int] = set()  # scenes the model gives no verdict for
        self.fail_calls = 0  # raise LlmError on the first n calls
        self.in_batch = in_batch or {}
        self.users: list[str] = []
        self.systems: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        self.systems.append(system)
        if self.fail_calls > 0:
            self.fail_calls -= 1
            raise LlmError("Gemini rate limit: try again in a minute")
        numbers = [int(n) for n in re.findall(r"^SCENE (\d+):", user, re.MULTILINE)]
        verdicts = [
            {
                "scene_number": n,
                "safety_flag": n in self.unsafe,
                "safety_reason": self.unsafe.get(n),
            }
            for n in numbers
            if n not in self.skip
        ]
        planted = [
            s
            for i, s in enumerate(self.spots)
            if self.in_batch.get(i, cast(int, s["scene_number"])) in numbers
        ]
        return json.dumps({"scenes": verdicts, "opportunities": planted})


FOOD = spot(1, ["Am comandat mic dejun din aplicație."], fit_score=9)


def test_batches_sizes() -> None:
    assert [len(b) for b in batches(SCENES_A)] == [4, 3]
    assert [len(b) for b in batches(SCENES_A[:3])] == [3]
    assert batches([]) == []


def test_detect_returns_validated_spots() -> None:
    fake = BatchFake([FOOD])
    detection = detect_opportunities(SCENES_A, client=fake)
    assert [o.scene_number for o in detection.opportunities] == [1]
    assert detection.opportunities[0].category == "food_delivery"
    assert detection.dropped == 0
    assert [s.scene_number for s in detection.scenes] == [1, 2, 3, 4, 5, 6, 7]
    assert detection.scenes[0].heading == SCENES_A[0].heading
    assert not any(s.safety_flag for s in detection.scenes)
    assert len(fake.users) == 2
    assert all("food_delivery" in s and "smartphones" in s for s in fake.systems)
    # the batches run in parallel: the calls arrive in any order
    assert sorted(u.split("\n", 1)[0] for u in fake.users) == [
        f"SCENE 1: {SCENES_A[0].heading}",
        f"SCENE 5: {SCENES_A[4].heading}",
    ]


def test_detect_unsafe_scene_drops_its_spots() -> None:
    gas = spot(5, ["Dragoș oprește la o benzinărie."], category="cars")
    fake = BatchFake([FOOD, gas], unsafe={5: "Drunk driving"})
    detection = detect_opportunities(SCENES_A, client=fake)
    assert [o.scene_number for o in detection.opportunities] == [1]
    assert detection.scenes[4].safety_flag is True
    assert detection.scenes[4].safety_reason == "Drunk driving"
    assert detection.dropped == 1


def test_detect_keeps_flagged_spot_in_safe_scene() -> None:
    energy = spot(
        4,
        ["Tudor ridică un bax de băuturi energizante."],
        category="energy_drinks",
        safety_flag=True,
        safety_reason="Energy drinks and young viewers",
    )
    detection = detect_opportunities(SCENES_A, client=BatchFake([energy]))
    [kept] = detection.opportunities
    assert kept.safety_flag is True
    assert kept.safety_reason == "Energy drinks and young viewers"


def test_detect_drops_lines_not_in_scene() -> None:
    wrong = spot(1, ["Am comandat mic dejun din aplicație.", "Avem buget de război."])
    detection = detect_opportunities(SCENES_A, client=BatchFake([wrong]))
    assert detection.opportunities == []
    assert detection.dropped == 1


def test_detect_accepts_wrapped_source_line() -> None:
    chips = spot(
        4,
        ["Tudor aruncă în el pachete de chips cu o precizie de baschetbalist."],
        category="grocery_retail",
    )
    detection = detect_opportunities(SCENES_A, client=BatchFake([chips]))
    assert [o.scene_number for o in detection.opportunities] == [4]


def test_detect_drops_unknown_category_and_foreign_scene() -> None:
    unlisted = spot(1, ["Am comandat mic dejun din aplicație."], category="lingerie")
    foreign = spot(6, ["Muzică tare."])
    fake = BatchFake([unlisted, foreign], in_batch={1: 1})
    detection = detect_opportunities(SCENES_A, client=fake)
    assert detection.opportunities == []
    assert detection.dropped == 2


def test_detect_sorts_by_scene_then_fit() -> None:
    weak = spot(1, ["Am comandat mic dejun din aplicație."], category="cars", fit_score=4)
    phone = spot(1, ["Ecranul e spart în"], category="smartphones", fit_score=7)
    chips = spot(4, ["Anda împinge un cărucior."], category="grocery_retail", fit_score=9)
    detection = detect_opportunities(SCENES_A, client=BatchFake([chips, weak, phone, FOOD]))
    assert [(o.scene_number, o.fit_score) for o in detection.opportunities] == [
        (1, 9),
        (1, 7),
        (1, 4),
        (4, 9),
    ]


def test_detect_missing_verdict_fails_closed() -> None:
    gas = spot(5, ["Dragoș oprește la o benzinărie."], category="cars")
    fake = BatchFake([FOOD, gas])
    fake.skip = {5}  # the model never gives scene 5 a verdict, not even on the retry
    detection = detect_opportunities(SCENES_A, client=fake)
    assert detection.scenes[4].safety_flag is True
    assert [o.scene_number for o in detection.opportunities] == [1]  # scene 5 has no spot
    assert detection.failed_scenes == (5, 6, 7)  # its whole batch is not trusted
    assert len(fake.users) == 3  # 2 batches, and the retry of the invalid one


def test_detect_accepts_diacritic_and_ligature_variants() -> None:
    cedilla = spot(1, ["Am comandat mic dejun din aplicaţie."])  # ţ instead of ț
    assert [
        o.scene_number
        for o in detect_opportunities(SCENES_A, client=BatchFake([cedilla])).opportunities
    ] == [1]
    scene = Scene(scene_number=1, heading="INT. A", text="Un ﬁlm cu Ştefan.")
    ligature = spot(1, ["Un film cu Ștefan."])
    detection = detect_opportunities([scene], client=BatchFake([ligature]))
    assert len(detection.opportunities) == 1


def test_detect_retries_a_rate_limited_batch() -> None:
    fake = BatchFake([FOOD])
    fake.fail_calls = 1
    detection = detect_opportunities(SCENES_A[:3], client=fake)
    assert len(fake.users) == 2
    assert [o.scene_number for o in detection.opportunities] == [1]
    assert detection.failed_scenes == ()


def test_detect_one_failed_batch_degrades() -> None:
    class OneBatchFails(BatchFake):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            if user.startswith("SCENE 5:"):
                raise LlmError("Gemini returned 500")
            return super().generate(system, user, schema)

    detection = detect_opportunities(SCENES_A, client=OneBatchFails([FOOD]))
    assert detection.failed_scenes == (5, 6, 7)
    assert all(detection.scenes[i].safety_flag for i in (4, 5, 6))
    assert not any(detection.scenes[i].safety_flag for i in (0, 1, 2, 3))
    assert [o.scene_number for o in detection.opportunities] == [1]


def test_detect_all_batches_failing_raises() -> None:
    fake = BatchFake([])
    fake.fail_calls = 99
    with pytest.raises(LlmError):
        detect_opportunities(SCENES_A, client=fake)


def test_scene_safety_requires_reason() -> None:
    with pytest.raises(ValidationError):
        SceneSafety(scene_number=5, safety_flag=True)
    with pytest.raises(ValidationError):
        SceneSafety(scene_number=5, safety_flag=True, safety_reason="  ")


# --- price_opportunities ------------------------------------------------------------------

ANDA_REACH = CastReach("ANDA", 1_320_141)
TUDOR_REACH = CastReach("TUDOR", 129_937)
CAST = [ANDA_REACH, TUDOR_REACH]


def opportunity(character: str | None, level: str = "prop") -> SceneOpportunity:
    return SceneOpportunity.model_validate(
        spot(1, ["Am comandat mic dejun din aplicație."], character=character)
        | {"integration_level": level}
    )


def prices(character: str | None, cast_reach: list[CastReach], **kw: str) -> list[float]:
    level = kw.get("level", "prop")
    production_type = cast(ProductionType, kw.get("type", "film"))
    priced = price_opportunities([opportunity(character, level)], production_type, cast_reach)
    return [p.value_eur for p in priced]


def test_price_uses_character_reach() -> None:
    [anda] = price_opportunities([opportunity("ANDA")], "film", CAST)
    assert anda.value_eur == 15960.42  # 6000 × 2.0 × (1 + 0.25 × 1.320141)
    assert anda.cast_median_views == 1_320_141
    assert anda.opportunity.character == "ANDA"
    assert prices("TUDOR", CAST) == [12389.81]  # 6000 × 2.0 × (1 + 0.25 × 0.129937)


def test_price_matches_character_loosely() -> None:
    assert prices("Anda", [TUDOR_REACH, ANDA_REACH]) == [15960.42]
    assert prices("ANDA (CONT'D)", [TUDOR_REACH, ANDA_REACH]) == [15960.42]
    assert prices("tudor", [CastReach("Tudor (V.O.)", 129_937), ANDA_REACH]) == [12389.81]
    assert prices("Ândă", [TUDOR_REACH, ANDA_REACH]) == [15960.42]


def test_price_unknown_character_uses_biggest_cast() -> None:
    assert prices("CURIER", [TUDOR_REACH, ANDA_REACH]) == [15960.42]
    assert prices(None, [TUDOR_REACH, ANDA_REACH]) == [15960.42]


def test_price_without_cast_is_base_times_level() -> None:
    assert prices("ANDA", [], level="hero") == [24000.0]
    assert prices("ANDA", [], level="subtle", type="youtube_show") == [2500.0]
    assert prices("ANDA", [CastReach("ANDA", None)], level="hero") == [24000.0]


def test_price_skips_member_without_views() -> None:
    assert prices("ANDA", [CastReach("ANDA", None), TUDOR_REACH]) == [12389.81]


def test_price_keeps_flagged_spots() -> None:
    flagged = opportunity("ANDA").model_copy(
        update={"safety_flag": True, "safety_reason": "Minors"}
    )
    [priced] = price_opportunities([flagged], "film", CAST)
    assert priced.value_eur == 15960.42
    assert priced.opportunity.safety_flag is True


def test_load_cast_reach_reads_views(conn: sqlite3.Connection, org: Organization) -> None:
    ana, _ = add_creator(conn, org.id, CreatorCreate(name="Ana"))
    tom, _ = add_creator(conn, org.id, CreatorCreate(name="Tom"))
    conn.execute("UPDATE creators SET median_views_10 = 1320141 WHERE id = ?", (ana.id,))
    conn.commit()
    reach = load_cast_reach(
        conn,
        org.id,
        [CastMemberInput(creator_id=ana.id, character="ANDA"), CastMemberInput(creator_id=tom.id)],
    )
    assert reach == [CastReach("ANDA", 1_320_141), CastReach(None, None)]


def test_load_cast_reach_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    stranger, _ = add_creator(conn, other.id, CreatorCreate(name="Stranger"))
    with pytest.raises(ValueError, match="Unknown creator"):
        load_cast_reach(conn, org.id, [CastMemberInput(creator_id=stranger.id, character="ANDA")])


def test_the_split_request_is_unchanged_so_cached_outlines_still_hit() -> None:
    """The split's schema and prompt are part of its cache key: the production type is asked
    in a call of its own, so an outline split cached before #116 is still found."""
    schema = SegmentHeadings.model_json_schema()
    assert set(schema["properties"]) == {"segments"}
    assert schema["required"] == ["segments"]
    assert "production_type" not in load_prompt("split_scenes")
    fake = FakeClient(segments([1, 2, 3, 4, 5, 6]))
    split_scenes(SCRIPT_B, client=fake)
    assert [c[0] for c in fake.calls] == [load_prompt("split_scenes")]


def test_opportunity_prompt_has_the_rubric() -> None:
    """The fit score follows a written scale, so scores spread instead of all landing on 9."""
    text = load_prompt("scene_opportunities", categories="food_delivery, tickets")
    for band in ("9-10", "7-8", "5-6", "3-4", "1-2"):
        assert band in text
    assert "in English" in text
    assert "Prefer 1-2 strong spots" not in text
    assert "food_delivery, tickets" in text


def test_detect_keeps_one_spot_per_category_in_a_scene() -> None:
    """Slots are keyed by (scene, category): the best score stays, the first of a tie."""
    lines = ["Am comandat mic dejun din aplicație."]
    low = spot(1, lines, fit_score=5)
    high = spot(1, lines, fit_score=9, fit_reason="Named in the dialogue.")
    tie_a = spot(1, lines, category="smartphones", fit_score=6, fit_reason="First.")
    tie_b = spot(1, lines, category="smartphones", fit_score=6, fit_reason="Second.")
    fake = BatchFake([low, high, tie_a, tie_b])
    first = detect_opportunities(SCENES_A, client=fake)
    again = detect_opportunities(SCENES_A, client=BatchFake([high, low, tie_a, tie_b]))
    one = [o for o in first.opportunities if o.scene_number == 1]
    assert sorted((o.category, o.fit_score) for o in one) == [
        ("food_delivery", 9),
        ("smartphones", 6),
    ]
    assert [o.fit_reason for o in one if o.category == "smartphones"] == ["First."]
    assert first.dropped == 2
    assert sorted((o.category, o.fit_score) for o in again.opportunities) == sorted(
        (o.category, o.fit_score) for o in one
    )
    assert again.dropped == 2


def _legacy_key_warm(monkeypatch: pytest.MonkeyPatch) -> list[Scene]:
    """Caches each batch under the pre-#192 prompt, then turns DEMO_MODE on."""
    categories = load_categories()
    for group in batches(SCENES_A):
        numbers = [s.scene_number for s in group]
        planted = [FOOD] if 1 in numbers else []
        warm = BatchFake(planted)
        call_llm(
            "scene_opportunities",
            batch_text(group),
            _batch_schema(numbers),
            client=warm,
            variables={"categories": ", ".join(categories)},
            prompt_file="scene_opportunities_legacy",
        )
    monkeypatch.setenv("DEMO_MODE", "1")
    return SCENES_A


def test_detect_demo_mode_replays_the_legacy_prompt_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    scenes = _legacy_key_warm(monkeypatch)
    fake = BatchFake([])
    detection = detect_opportunities(scenes, client=fake)
    assert fake.users == []  # the replay made no call
    assert [o.scene_number for o in detection.opportunities] == [1]
    assert detection.failed_scenes == ()


def test_detect_demo_mode_full_miss_is_a_handled_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    with pytest.raises(LlmError):
        detect_opportunities(SCENES_A, client=BatchFake([]))
