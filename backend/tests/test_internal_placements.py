"""Placing the org's own assets in safe scenes with one Flash call (#27, Task 4)."""

import json
from pathlib import Path

import pytest

from app.services.cache import JsonValue
from app.services.internal_assets import load_internal_assets, place_internal_assets
from app.services.pricing import internal_asset_price
from app.services.scenes import split_by_headings

SCRIPT_A = (Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt").read_text(
    encoding="utf-8"
)
SAFE = [s for s in split_by_headings(SCRIPT_A) if s.scene_number != 5]
ORG = "global-records-group"
FESTIVAL = "owned-event-beach-please"
NIBIRU = "owned-event-nibiru"
TRACK = "music-sync-placeholder-track"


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
                    {"asset_id": a, "scene_number": n, "reason": f"{a} fits scene {n}."}
                    for a, n in self.placements
                ]
            }
        )


def _price(asset_id: str) -> float:
    (entry,) = [e for e in load_internal_assets()[ORG] if e.id == asset_id]
    return internal_asset_price(entry.base_price_eur)


def test_place_maps_model_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([(FESTIVAL, 3), (TRACK, 6)])
    drafts = place_internal_assets(ORG, SAFE, client=fake)
    assert [(d.asset.id, d.scene_number) for d in drafts] == [(FESTIVAL, 3), (TRACK, 6)]
    assert drafts[0].scene_heading == SAFE[2].heading
    assert drafts[0].reason == f"{FESTIVAL} fits scene 3."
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
    drafts = place_internal_assets(ORG, SAFE, client=fake)
    assert [(d.asset.id, d.scene_number) for d in drafts] == [(FESTIVAL, 3)]


def test_place_drops_unknown_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([("made-up", 3), (TRACK, 6)])
    drafts = place_internal_assets(ORG, SAFE, client=fake)
    assert [d.asset.id for d in drafts] == [TRACK]


def test_place_one_per_scene_and_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    fake = FakePlacer([(NIBIRU, 3), (FESTIVAL, 3)])
    drafts = place_internal_assets(ORG, SAFE, client=fake)
    assert [(d.asset.id, d.scene_number) for d in drafts] == [(FESTIVAL, 3)]


def test_place_no_assets_no_call() -> None:
    fake = FakePlacer([(FESTIVAL, 3)])
    assert place_internal_assets("unknown-org", SAFE, client=fake) == []
    assert place_internal_assets(ORG, [], client=fake) == []
    assert fake.users == []
