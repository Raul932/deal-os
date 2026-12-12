from pathlib import Path

import pytest
from pydantic import ValidationError

from app.graphs.inbound import select_tier2
from app.models.schemas import InternalAsset, OwnAssetKind
from app.services.internal_assets import (
    MAX_TRACKS_PER_DEAL,
    load_internal_assets,
    offered_tracks,
    owned_events,
)
from app.services.own_assets import AssetRow
from app.services.severity import AskingBrand


def asset_row(
    key: str,
    name: str,
    price: float,
    partners: list[str] | None = None,
    kind: OwnAssetKind = "owned_event",
    *,
    asset_id: int = 1,
    categories: list[str] | None = None,
) -> AssetRow:
    return AssetRow(
        id=asset_id,
        org_id=1,
        key=key,
        kind=kind,
        name=name,
        description="d",
        price_eur=price,
        partners=partners or [],
        content_item_id=None,
        creator_id=None,
        theme=None,
        categories=categories or [],
        categories_source="lyrics" if categories else "none",
    )


TWO_EVENTS = [
    asset_row("owned-event-beach-please", "Beach, Please!", 25000, ["Coca-Cola"]),
    asset_row("owned-event-nibiru", "NIBIRU", 20000),
]


def _asking(brand: str, competitors: tuple[str, ...] = ()) -> AskingBrand:
    return AskingBrand(
        brand=brand,
        name_variants=(brand,),
        competitors=competitors,
        cooldown_days=60,
        exclusions=(),
    )


def _yaml(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "internal_assets.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_owned_events_offered_with_prices() -> None:
    events = owned_events(TWO_EVENTS, _asking("Lidl", ("Kaufland",)))
    assert [e.id for e in events.offered] == ["owned-event-beach-please", "owned-event-nibiru"]
    assert [e.price_eur for e in events.offered] == [25000.0, 20000.0]
    assert all(e.kind == "owned_event" for e in events.offered)
    assert events.left_out == []


def test_owned_events_left_out_for_competitor_partner() -> None:
    events = owned_events(TWO_EVENTS, _asking("Pepsi", ("Coca-Cola",)))
    assert [e.name for e in events.offered] == ["NIBIRU"]
    assert events.left_out == [("Beach, Please!", "Coca-Cola")]


def test_owned_events_partner_matches_any_spelling() -> None:
    fest = [asset_row("e1", "Fest", 100, ["Coca Cola", "Cola Țuică"])]
    events = owned_events(fest, _asking("Pepsi", ("Pepsi-Co", "COCA-COLA")))
    assert events.offered == []
    assert events.left_out == [("Fest", "Coca Cola")]
    # Diacritics fold too.
    events = owned_events(fest, _asking("Pepsi", ("cola tuica",)))
    assert events.left_out == [("Fest", "Cola Țuică")]


def test_owned_events_own_partner_is_offered() -> None:
    events = owned_events(TWO_EVENTS, _asking("Coca-Cola", ("Pepsi",)))
    assert len(events.offered) == 2


def test_owned_events_none_without_assets() -> None:
    events = owned_events([], _asking("Pepsi", ("Coca-Cola",)))
    assert events.offered == []
    assert events.left_out == []


def test_owned_events_skips_tracks() -> None:
    track = [asset_row("track", "A track", 100, kind="music_sync")]
    assert owned_events(track, _asking("Pepsi")).offered == []


def track(key: str, price: float, categories: list[str], asset_id: int = 1) -> AssetRow:
    return asset_row(key, key, price, kind="music_sync", asset_id=asset_id, categories=categories)


def as_track(key: str, price: float) -> InternalAsset:
    return InternalAsset(id=key, kind="music_sync", name=key, description="d", price_eur=price)


def test_offered_tracks_match_the_category() -> None:
    assets = [
        track("summer", 8000, ["soft_drinks"]),
        asset_row("fest", "Fest", 25000, categories=["soft_drinks"]),  # an event never
    ]
    assert [t.id for t in offered_tracks(assets, "Soft_Drinks")] == ["summer"]
    assert offered_tracks(assets, "beer") == []
    assert offered_tracks(assets, None) == []
    assert [(t.kind, t.price_eur) for t in offered_tracks(assets, "soft_drinks")] == [
        ("music_sync", 8000.0)
    ]


def test_offered_tracks_highest_price_first_then_id() -> None:
    assets = [
        track("cheap", 7000, ["beer"], asset_id=1),
        track("dear-late", 9000, ["beer"], asset_id=3),
        track("dear-early", 9000, ["beer"], asset_id=2),
    ]
    assert [t.id for t in offered_tracks(assets, "beer")] == ["dear-early", "dear-late", "cheap"]


def test_tier2_takes_two_tracks_at_most() -> None:
    tracks = [as_track("a", 9000), as_track("b", 8000), as_track("c", 7000)]
    pick = select_tier2(0.0, [], [], 100_000, tracks=tracks)
    assert MAX_TRACKS_PER_DEAL == 2
    assert [a.id for a in pick.internal_assets] == ["a", "b"]
    assert pick.total_eur == 17000.0


def test_a_track_over_the_cap_is_skipped_and_the_next_tried() -> None:
    # Tier 1 at 9,000 and a 10,000 budget: the cap is 22,000, so 11,000 is left after the event.
    event = InternalAsset(id="e", kind="owned_event", name="e", description="d", price_eur=2000)
    tracks = [as_track("big", 12000), as_track("small", 4000), as_track("tiny", 1000)]
    pick = select_tier2(9000.0, [], [event], 10_000, tracks=tracks)
    assert [a.id for a in pick.internal_assets] == ["e", "small", "tiny"]
    assert pick.total_eur == 16000.0 <= pick.cap_eur


def test_load_internal_assets_rejects_duplicate_id(tmp_path: Path) -> None:
    path = _yaml(
        tmp_path,
        """
demo-org:
  - {id: e1, kind: owned_event, name: A, description: d, base_price_eur: 1}
  - {id: e1, kind: owned_event, name: B, description: d, base_price_eur: 2}
""",
    )
    with pytest.raises(ValueError, match="e1"):
        load_internal_assets(path)


def test_load_internal_assets_rejects_unknown_kind(tmp_path: Path) -> None:
    path = _yaml(
        tmp_path,
        """
demo-org:
  - {id: e1, kind: concert, name: A, description: d, base_price_eur: 1}
""",
    )
    with pytest.raises(ValidationError):
        load_internal_assets(path)


def test_shipped_internal_assets_file_loads() -> None:
    entries = load_internal_assets()["global-records-group"]
    assert [a.name for a in entries if a.kind == "owned_event"] == ["Beach, Please!", "NIBIRU"]
    assert {a.kind for a in entries} == {"owned_event"}


def test_offered_tracks_skip_a_track_the_exclusions_rule_out() -> None:
    assets = [
        track("party", 9000, ["soft_drinks", "beer"], asset_id=1),
        track("calm", 5000, ["soft_drinks"], asset_id=2),
    ]
    assert [t.id for t in offered_tracks(assets, "soft_drinks")] == ["party", "calm"]
    assert [t.id for t in offered_tracks(assets, "soft_drinks", ["alcohol"])] == ["calm"]
    assert [t.id for t in offered_tracks(assets, "soft_drinks", ["Beer"])] == ["calm"]
