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
    batches,
    detect_opportunities,
    load_cast_reach,
    price_opportunities,
    split_scenes,
)
from app.models.schemas import (
    CastMemberInput,
    CreatorCreate,
    Organization,
    ProductionType,
    SceneOpportunity,
)
from app.services.cache import JsonValue
from app.services.llm import LlmValidationError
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


# --- detect_opportunities -----------------------------------------------------------------

SCENES_A = split_by_headings(SCRIPT_A)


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
        self.in_batch = in_batch or {}
        self.users: list[str] = []
        self.systems: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        self.systems.append(system)
        numbers = [int(n) for n in re.findall(r"^SCENE (\d+):", user, re.MULTILINE)]
        verdicts = [
            {
                "scene_number": n,
                "safety_flag": n in self.unsafe,
                "safety_reason": self.unsafe.get(n),
            }
            for n in numbers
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
    jewelry = spot(1, ["Am comandat mic dejun din aplicație."], category="jewelry")
    foreign = spot(6, ["Muzică tare."])
    fake = BatchFake([jewelry, foreign], in_batch={1: 1})
    detection = detect_opportunities(SCENES_A, client=fake)
    assert detection.opportunities == []
    assert detection.dropped == 2


def test_detect_sorts_by_scene_then_fit() -> None:
    weak = spot(1, ["Am comandat mic dejun din aplicație."], fit_score=4)
    phone = spot(1, ["Ecranul e spart în"], category="smartphones", fit_score=7)
    chips = spot(4, ["Anda împinge un cărucior."], category="grocery_retail", fit_score=9)
    detection = detect_opportunities(SCENES_A, client=BatchFake([chips, weak, phone, FOOD]))
    assert [(o.scene_number, o.fit_score) for o in detection.opportunities] == [
        (1, 9),
        (1, 7),
        (1, 4),
        (4, 9),
    ]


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
