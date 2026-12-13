"""The demo seed's pure helpers (#193). The seed itself is checked by two real runs on a scratch
copy of the data (Task 8 of the plan)."""

import argparse
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.models.schemas import (
    DealRef,
    OfferSummary,
    ProductionSummary,
    SlotHold,
    TrackCandidate,
    VaultSlot,
)
from scripts.seed_demo import (
    TRACKS_PER_ARTIST,
    DealEntry,
    Seeder,
    brands_without_image,
    copies_to_delete,
    find_deal,
    load_deals,
    load_slate,
    main,
    oldest_by_title,
    pick_tracks,
    resolve_cast,
    script_changed,
    shared_data_problem,
    status_steps,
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
        assert deal.brand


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


def test_copies_to_delete_never_matches_by_substring() -> None:
    productions = [
        summary(1, "Weekend la mare"),
        summary(2, "Weekend la mare 2"),
        summary(3, "Weekend la mare - trailer"),
        summary(4, "Weekend la mare (copy 2)"),
    ]
    assert copies_to_delete(productions) == (1, [4])


def test_copies_to_delete_does_nothing_without_the_canonical_title() -> None:
    productions = [summary(2, "Weekend la mare (AC-06)"), summary(3, "Weekend la mare (copy 1)")]
    assert copies_to_delete(productions) == (None, [])


def test_oldest_by_title_ignores_list_order() -> None:
    newest_first = [summary(9, "Weekend la mare"), summary(3, "Weekend la mare"), summary(5, "X")]
    assert oldest_by_title(newest_first) == {"Weekend la mare": 3, "X": 5}
    assert oldest_by_title(list(reversed(newest_first))) == {"Weekend la mare": 3, "X": 5}


def test_shared_data_guard(tmp_path: Path) -> None:
    shared = tmp_path / "data"
    shared.mkdir()
    assert shared_data_problem(None, shared) is not None
    assert shared_data_problem("", shared) is not None
    assert shared_data_problem(str(shared), shared) is not None
    assert shared_data_problem(str(tmp_path / "scratch"), shared) is None


def test_main_refuses_without_data_dir(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.setattr("scripts.seed_demo.load_env", lambda: None)
    assert main([]) == 2
    out = capsys.readouterr().out
    assert "refusing to run" in out
    assert "--allow-shared-data" in out


def offer(offer_id: int, brand: str, status: str = "sent", archived: bool = False) -> OfferSummary:
    return OfferSummary.model_validate(
        {
            "id": offer_id,
            "source": "brief",
            "brand": brand,
            "category": "x",
            "status": status,
            "created_at": datetime(2026, 12, 13, tzinfo=UTC),
            "updated_at": None,
            "archived_at": datetime(2026, 12, 13, tzinfo=UTC) if archived else None,
            "total_eur": 1.0,
            "budget_eur": None,
            "included_count": 1,
            "blocked_count": 0,
            "earlier_runs": [],
        }
    )


def test_find_deal_is_by_brand_from_deals_yaml_or_recorded_id() -> None:
    entry = DealEntry(brief=Path("b.txt"), brand="Lidl", status="won")
    assert find_deal(entry, [offer(4, "Lidl", "sent")], None) is not None
    assert find_deal(entry, [offer(4, "lidl", "won")], None) is not None
    # recorded offer found although the parse named the brand differently
    assert find_deal(entry, [offer(7, "Lidl Romania")], 7) is not None
    assert find_deal(entry, [offer(7, "Lidl Romania")], None) is None
    assert find_deal(entry, [offer(4, "Lidl", archived=True)], None) is None


def test_status_steps_only_move_forward() -> None:
    assert status_steps("draft", "won") == ["sent", "won"]
    assert status_steps("sent", "won") == ["won"]
    assert status_steps("won", "sent") == []
    assert status_steps("sent", "sent") == []


def test_script_changed_warns_input(tmp_path: Path) -> None:
    script = tmp_path / "s.txt"
    script.write_text("INT. CASA\nHello\n", encoding="utf-8")
    assert not script_changed("INT. CASA\nHello", script)
    assert script_changed("INT. CASA\nOld text", script)


def test_changed_script_prints_the_reanalyze_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "s.txt"
    script.write_text("new text", encoding="utf-8")
    entry = load_slate()[0]
    entry = type(entry)(
        title="Buzz House",
        file=script,
        type=entry.type,
        entity=entry.entity,
        budget_eur=entry.budget_eur,
        cast=(),
    )
    seeder = Seeder(cast(Any, None), 1, argparse.Namespace(reanalyze=[]))
    production = SimpleNamespace(budget_eur=entry.budget_eur, entity_id=1, cast=[])
    analysis = SimpleNamespace(production=production, slots=[1])

    def fake_analysis(production_id: int) -> SimpleNamespace:
        return analysis

    def fake_text(production_id: int) -> str:
        return "old text"

    monkeypatch.setattr(seeder, "analysis", fake_analysis)
    monkeypatch.setattr(seeder, "stored_text", fake_text)
    seeder.update_existing(5, entry, 1, [])
    out = capsys.readouterr().out
    assert 'script changed for Buzz House; rerun with --reanalyze "Buzz House" to apply' in out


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
        vslot(
            1, status="sold", deals=[deal("Lidl", "sold")], image_url="s1.png", image_kind="still"
        ),
        vslot(
            2, status="sold", deals=[deal("lidl", "sold")], image_url="s2.png", image_kind="still"
        ),
        vslot(3, suggested_brands=suggested, image_url="s3.png", image_kind="still"),
        vslot(
            4,
            suggested_brands=suggested,
            image_url="p.png",
            image_brand="Fanta",
            image_kind="suggested",
        ),
        vslot(5, suggested_brands=[{"brand": "Pepsi", "reason": "r", "is_affinity": False}]),
    ]
    assert brands_without_image(slots) == ["Lidl", "Fanta"]


class FakeSeeder(Seeder):
    """A Seeder whose app answers are scripted: `deals` is what the Vault shows for the copy,
    `refuse` the DELETE answer."""

    def __init__(self, copy_slots: list[VaultSlot], refuse: bool) -> None:
        super().__init__(cast(Any, None), 1, argparse.Namespace())
        self.slots = copy_slots
        self.refuse = refuse
        self.calls: list[tuple[str, str]] = []

    def overview(self) -> Any:
        return SimpleNamespace(slots=self.slots)

    def call(self, method: str, url: str, **kwargs: Any) -> Any:
        self.calls.append((method, url))
        if method == "DELETE" and self.refuse:
            self.fail(f"{method} {url}: 409 A slot of this script is published")
            return None
        if url.endswith("/release"):
            offer_id = kwargs["json"]["offer_id"]
            for slot in self.slots:
                slot.deals = [d for d in slot.deals if d.offer_id != offer_id]
        return object()


def sold_to_a_and_listed_by_b() -> VaultSlot:
    a = deal("Glovo", "sold").model_copy(update={"offer_id": 10})
    b = deal("Pepsi", "none").model_copy(update={"offer_id": 11})
    return vslot(1, production_id=7, status="sold", deals=[a, b])


def test_clean_copy_releases_until_free_then_deletes_then_archives() -> None:
    slot = sold_to_a_and_listed_by_b()
    seeder = FakeSeeder([slot], refuse=False)

    def release_hands_over(method: str, url: str, **kwargs: Any) -> Any:
        result = FakeSeeder.call(seeder, method, url, **kwargs)
        if url.endswith("/release") and kwargs["json"]["offer_id"] == 10:
            slot.deals = [d.model_copy(update={"hold": "reserved"}) for d in slot.deals]
        return result

    seeder.call = release_hands_over  # type: ignore[method-assign]
    assert seeder.clean_copy(7, "Weekend la mare (copy 1)")
    kinds = [(m, u.rsplit("/", 1)[-1]) for m, u in seeder.calls]
    assert kinds.count(("POST", "release")) == 2  # A, then B once A's release handed it over
    delete_at = kinds.index(("DELETE", "7"))
    archived = [
        i for i, (m, _) in enumerate(kinds) if m == "PATCH" and "offers" in seeder.calls[i][1]
    ]
    assert archived and min(archived) > delete_at


def test_clean_copy_on_409_archives_nothing_and_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    seeder = FakeSeeder([sold_to_a_and_listed_by_b()], refuse=True)
    assert not seeder.clean_copy(7, "Weekend la mare (copy 1)")
    assert not [c for c in seeder.calls if "/api/offers/" in c[1]]
    out = capsys.readouterr().out
    assert "NOT deleted 7" in out
    assert "none archived" in out
