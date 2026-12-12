"""Placing the org's own assets in safe scenes with one Flash call (#27, Task 4)."""

import json
from pathlib import Path

import pytest

from app.services.cache import JsonValue
from app.services.internal_assets import place_internal_assets
from app.services.llm import LlmError
from app.services.pricing import internal_asset_price
from app.services.scenes import split_by_headings
from tests.test_internal_assets import asset_row

SCRIPT_A = (Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt").read_text(
    encoding="utf-8"
)
SAFE = [s for s in split_by_headings(SCRIPT_A) if s.scene_number != 5]
FESTIVAL = "owned-event-beach-please"
NIBIRU = "owned-event-nibiru"
TRACK = "asset-7"
# The organization's own assets, as `own_assets.list_assets` returns them (#138).
ASSETS = [
    asset_row(FESTIVAL, "Beach, Please!", 25000, ["Coca-Cola"]),
    asset_row(NIBIRU, "NIBIRU", 20000),
    asset_row(TRACK, "Dance track", 8000, kind="music_sync"),
]


class FakePlacer:
    def __init__(self, placements: list[tuple[str, int]]) -> None:
        self.placements = placements
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake-placer"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        return json.dumps(
            {
                "placements": [
                    {"asset_id": a, "scene_number": n, "reason": f"{a} fits the scene."}
                    for a, n in self.placements
                ]
            }
        )


def _price(asset_id: str) -> float:
    (entry,) = [a for a in ASSETS if a.key == asset_id]
    return internal_asset_price(entry.price_eur)


def test_place_maps_model_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([(FESTIVAL, 3), (TRACK, 6)])
    drafts = place_internal_assets(ASSETS, SAFE, client=fake)
    assert [(d.asset.key, d.scene_number) for d in drafts] == [(FESTIVAL, 3), (TRACK, 6)]
    assert drafts[0].scene_heading == SAFE[2].heading
    assert drafts[0].reason == f"{FESTIVAL} fits the scene."
    assert drafts[0].value_eur == _price(FESTIVAL)
    assert drafts[1].value_eur == _price(TRACK)
    (user,) = fake.users
    sent = json.loads(user)
    assert [s["scene_number"] for s in sent["scenes"]] == [1, 2, 3, 4, 6, 7]
    assert {a["id"] for a in sent["assets"]} >= {FESTIVAL, TRACK}


def test_place_drops_unsafe_scene_and_repeats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([(TRACK, 5), (FESTIVAL, 3), (FESTIVAL, 6)])
    drafts = place_internal_assets(ASSETS, SAFE, client=fake)
    assert [(d.asset.key, d.scene_number) for d in drafts] == [(FESTIVAL, 3)]


def test_place_drops_unknown_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([("made-up", 3), (TRACK, 6)])
    drafts = place_internal_assets(ASSETS, SAFE, client=fake)
    assert [d.asset.key for d in drafts] == [TRACK]


def test_place_one_per_scene_and_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([(NIBIRU, 3), (FESTIVAL, 3)])
    drafts = place_internal_assets(ASSETS, SAFE, client=fake)
    assert [(d.asset.key, d.scene_number) for d in drafts] == [(FESTIVAL, 3)]


def test_place_no_assets_no_call() -> None:
    fake = FakePlacer([(FESTIVAL, 3)])
    assert place_internal_assets([], SAFE, client=fake) == []
    assert place_internal_assets(ASSETS, [], client=fake) == []
    assert fake.users == []


class ReasonPlacer:
    """Answers with `reasons` in turn, the last one again after that."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "fake-reasons"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        reason = self.reasons[min(self.calls, len(self.reasons) - 1)]
        self.calls += 1
        return json.dumps(
            {"placements": [{"asset_id": FESTIVAL, "scene_number": 3, "reason": reason}]}
        )


@pytest.mark.parametrize(
    "bad",
    [
        "Worth about 15000 in exposure.",
        "Worth fifteen thousand euros.",
        "A fit, say \u20ac5k.",
        "One of a kind.",
    ],
)
def test_reason_with_number_or_currency_is_retried(
    bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = ReasonPlacer([bad, "Fits the beach party."])
    (draft,) = place_internal_assets(ASSETS, SAFE, client=fake)
    assert fake.calls == 2
    assert draft.reason == "Fits the beach party."


def test_reason_with_number_twice_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = ReasonPlacer(["Worth 15000."])
    with pytest.raises(LlmError):
        place_internal_assets(ASSETS, SAFE, client=fake)
