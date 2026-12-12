from pathlib import Path

import pytest
from pydantic import ValidationError

from app.services.internal_assets import load_internal_assets, owned_events
from app.services.severity import AskingBrand

TWO_EVENTS = """
demo-org:
  - id: owned-event-beach-please
    kind: owned_event
    name: "Beach, Please!"
    description: "Stage branding"
    base_price_eur: 25000
    partners: [Coca-Cola]
  - id: owned-event-nibiru
    kind: owned_event
    name: "NIBIRU"
    description: "On-site presence"
    base_price_eur: 20000
"""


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


def test_owned_events_offered_with_prices(tmp_path: Path) -> None:
    path = _yaml(tmp_path, TWO_EVENTS)
    events = owned_events("demo-org", _asking("Lidl", ("Kaufland",)), path)
    assert [e.id for e in events.offered] == ["owned-event-beach-please", "owned-event-nibiru"]
    assert [e.price_eur for e in events.offered] == [25000.0, 20000.0]
    assert all(e.kind == "owned_event" for e in events.offered)
    assert events.left_out == []


def test_owned_events_left_out_for_competitor_partner(tmp_path: Path) -> None:
    path = _yaml(tmp_path, TWO_EVENTS)
    events = owned_events("demo-org", _asking("Pepsi", ("Coca-Cola",)), path)
    assert [e.name for e in events.offered] == ["NIBIRU"]
    assert events.left_out == [("Beach, Please!", "Coca-Cola")]


def test_owned_events_partner_matches_any_spelling(tmp_path: Path) -> None:
    path = _yaml(
        tmp_path,
        """
demo-org:
  - id: e1
    kind: owned_event
    name: "Fest"
    description: "d"
    base_price_eur: 100
    partners: ["Coca Cola", "Cola Țuică"]
""",
    )
    events = owned_events("demo-org", _asking("Pepsi", ("Pepsi-Co", "COCA-COLA")), path)
    assert events.offered == []
    assert events.left_out == [("Fest", "Coca Cola")]
    # Diacritics fold too.
    events = owned_events("demo-org", _asking("Pepsi", ("cola tuica",)), path)
    assert events.left_out == [("Fest", "Cola Țuică")]


def test_owned_events_own_partner_is_offered(tmp_path: Path) -> None:
    path = _yaml(tmp_path, TWO_EVENTS)
    events = owned_events("demo-org", _asking("Coca-Cola", ("Pepsi",)), path)
    assert len(events.offered) == 2


def test_owned_events_unknown_org_is_empty(tmp_path: Path) -> None:
    path = _yaml(tmp_path, TWO_EVENTS)
    events = owned_events("ui-made-org", _asking("Pepsi", ("Coca-Cola",)), path)
    assert events.offered == []
    assert events.left_out == []


def test_owned_events_skips_other_kinds(tmp_path: Path) -> None:
    path = _yaml(
        tmp_path,
        """
demo-org:
  - id: track
    kind: music_sync
    name: "A track"
    description: "d"
    base_price_eur: 100
""",
    )
    assert owned_events("demo-org", _asking("Pepsi"), path).offered == []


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
    assets = load_internal_assets()
    entries = assets["global-records-group"]
    names = [a.name for a in entries if a.kind == "owned_event"]
    assert names == ["Beach, Please!", "NIBIRU"]
    assert {a.kind for a in entries} == {"owned_event", "music_sync", "cameo"}
