from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models.schemas import OwnAssetKind
from app.services.internal_assets import load_internal_assets, owned_events
from app.services.own_assets import AssetRow
from app.services.severity import AskingBrand


def asset_row(
    key: str,
    name: str,
    price: float,
    partners: list[str] | None = None,
    kind: OwnAssetKind = "owned_event",
) -> AssetRow:
    return AssetRow(
        id=1,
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
        categories=[],
        categories_source="none",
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
