"""The demo seed's pure helpers (#193). The seed itself is checked by two real runs on a scratch
copy of the data (Task 8 of the plan)."""

from collections import Counter
from datetime import UTC, datetime
from typing import Any

import pytest

from app.models.schemas import DealRef, ProductionSummary, SlotHold, TrackCandidate, VaultSlot
from scripts.seed_demo import (
    TRACKS_PER_ARTIST,
    brands_without_image,
    copies_to_delete,
    load_deals,
    load_slate,
    pick_tracks,
    resolve_cast,
)


def test_slate_has_six_productions_two_per_type() -> None:
    slate = load_slate()
    assert len(slate) == 6
    assert Counter(e.type for e in slate) == {"film": 2, "youtube_show": 2, "music_video": 2}
    for entry in slate:
        assert entry.file.is_file(), entry.file
        assert entry.cast, entry.title
    assert len({e.title for e in slate}) == 6


def test_every_deal_brief_exists() -> None:
    deals = load_deals()
    assert [d.status for d in deals].count("won") == 2
    for deal in deals:
        assert deal.brief.is_file(), deal.brief
        assert deal.status in {"draft", "sent", "won"}


def test_resolve_cast_by_folded_name() -> None:
    (entry,) = [e for e in load_slate() if e.title == "Weekend la mare"]
    members = resolve_cast(entry, {"cezara cristescu": 27, "theo zeciu": 23})
    assert [(m.creator_id, m.character) for m in members] == [(27, "ANDA"), (23, "TUDOR")]


def test_resolve_cast_names_the_unknown_creator() -> None:
    (entry,) = [e for e in load_slate() if e.title == "Weekend la mare"]
    with pytest.raises(ValueError, match="Theo Zeciu"):
        resolve_cast(entry, {"cezara cristescu": 27})


def summary(production_id: int, title: str) -> ProductionSummary:
    return ProductionSummary(
        id=production_id,
        title=title,
        type="film",
        type_source="user",
        created_at=datetime(2026, 12, 12, tzinfo=UTC),
        status="ready",
        step_count=4,
        slot_count=0,
        draft_slots=0,
        slots_value_eur=0.0,
        removable=True,
    )


def test_copies_to_delete_keeps_the_oldest_exact_title() -> None:
    titles = [
        "Weekend la mare",
        "Weekend la mare",
        "Weekend la mare (AC-06)",
        "script aWeekend la mare (#29 check)",
        "Buzz House: Prima noapte în casă",
    ]
    productions = [summary(i, t) for i, t in enumerate(titles, start=1)]
    assert copies_to_delete(list(reversed(productions))) == (1, [2, 3, 4])
    assert copies_to_delete([summary(9, "Buzz House")]) == (None, [])


def candidate(item: int, artist: str, views: int | None) -> TrackCandidate:
    return TrackCandidate(
        content_item_id=item, title=f"Song {item}", artist=artist, views=views, url="u"
    )


def test_pick_tracks_caps_per_artist_and_in_total() -> None:
    candidates = [
        candidate(1, "INNA", 900),
        candidate(2, "INNA", 800),
        candidate(3, "Inna", 700),
        candidate(4, "The Motans", 600),
        candidate(5, "Carla's Dreams", None),
        candidate(6, "Antonia", 500),
    ]
    picked = pick_tracks(candidates, 4)
    assert [c.content_item_id for c in picked] == [1, 2, 4, 6]
    assert max(Counter(c.artist.lower() for c in picked).values()) <= TRACKS_PER_ARTIST
    assert [c.content_item_id for c in pick_tracks(candidates, 10)] == [1, 2, 4, 6, 5]


def vslot(slot_id: int, **overrides: Any) -> VaultSlot:
    fields: dict[str, Any] = {
        "id": slot_id,
        "production_id": 1,
        "production_title": "Weekend la mare",
        "production_type": "film",
        "scene_number": 1,
        "scene_heading": "INT. X",
        "category": "soft_drinks",
        "safety_flag": False,
        "value_eur": 1.0,
        "status": "published",
        "is_internal": False,
        "source_lines": [],
        "suggested_brands": [],
        "blocked_brands": [],
        "previews": [],
        "offer_ids": [],
        "deals": [],
    }
    fields.update(overrides)
    return VaultSlot.model_validate(fields)


def deal(brand: str, hold: SlotHold) -> DealRef:
    return DealRef(
        offer_id=1,
        brand=brand,
        status="won" if hold == "sold" else "sent",
        created_at=datetime(2026, 12, 13, tzinfo=UTC),
        hold=hold,
        released=False,
    )


def test_brands_without_image_lists_still_slots_once() -> None:
    suggested = [{"brand": "Fanta", "reason": "r", "is_affinity": False}]
    slots = [
        vslot(1, status="sold", deals=[deal("Lidl", "sold")], image_url="s1.png"),
        vslot(2, status="sold", deals=[deal("lidl", "sold")], image_url="s2.png"),
        vslot(3, suggested_brands=suggested, image_url="s3.png"),
        vslot(4, suggested_brands=suggested, image_url="p.png", image_brand="Fanta"),
        vslot(5, suggested_brands=[{"brand": "Pepsi", "reason": "r", "is_affinity": False}]),
    ]
    assert brands_without_image(slots) == ["Lidl", "Fanta"]
