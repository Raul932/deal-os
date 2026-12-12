"""Own assets in the database (#138): the table, the one-time import of internal_assets.yaml,
the service, track candidates and scene fits."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.models.db import create_tables
from app.models.schemas import (
    InternalAsset,
    OfferTier,
    Organization,
    OwnAssetCreate,
    OwnAssetKind,
    OwnAssetUpdate,
)
from app.services import holds, internal_assets
from app.services.internal_assets import load_internal_assets
from app.services.offers import get_offer, save_offer
from app.services.orgs import create_org
from app.services.own_assets import (
    AssetConflict,
    AssetInvalid,
    AssetRow,
    create_asset,
    delete_asset,
    get_asset,
    list_assets,
    scene_fits,
    track_candidates,
    update_asset,
)
from tests.test_offers import sample_offer
from tests.test_vault import add_production

NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)

YAML = """
demo-org:
  - id: owned-event-fest
    kind: owned_event
    name: "Fest"
    description: "Stage branding"
    base_price_eur: 25000
    partners: [Coca-Cola, " Lidl "]
  - id: music-sync-track
    kind: music_sync
    name: "A track"
    description: "d"
    base_price_eur: 8000
  - id: cameo-someone
    kind: cameo
    name: "A cameo"
    description: "d"
    base_price_eur: 10000
not-in-the-database:
  - id: owned-event-other
    kind: owned_event
    name: "Other"
    description: "d"
    base_price_eur: 1000
"""


def add_asset(
    conn: sqlite3.Connection,
    org_id: int,
    name: str,
    price: float = 25000.0,
    partners: list[str] | None = None,
    kind: OwnAssetKind = "owned_event",
    *,
    key: str | None = None,
    description: str = "Stage branding",
) -> AssetRow:
    """An own asset, as the app saves it; `key` sets an imported festival's key."""
    asset = create_asset(
        conn,
        org_id,
        OwnAssetCreate(
            kind=kind, name=name, description=description, price_eur=price, partners=partners or []
        ),
        NOW,
    )
    if key is not None:
        conn.execute("UPDATE own_assets SET key = ? WHERE id = ?", (key, asset.id))
        conn.commit()
        found = get_asset(conn, org_id, asset.id)
        assert found is not None
        return found
    return asset


def add_video(
    conn: sqlite3.Connection,
    org_id: int,
    artist: str,
    title: str,
    views: int,
    *,
    entity_kind: str = "label",
    platform: str = "youtube",
) -> int:
    """A content item of a roster creator of `org_id` signed to an entity of `entity_kind`."""
    entity = conn.execute(
        "SELECT id FROM entities WHERE org_id = ? AND kind = ?", (org_id, entity_kind)
    ).fetchone()
    entity_id = (
        entity["id"]
        if entity
        else conn.execute(
            "INSERT INTO entities (org_id, name, kind) VALUES (?, ?, ?)",
            (org_id, f"{entity_kind} {org_id}", entity_kind),
        ).lastrowid
    )
    creator = conn.execute(
        "SELECT id FROM creators WHERE org_id = ? AND name = ?", (org_id, artist)
    ).fetchone()
    creator_id = (
        creator["id"]
        if creator
        else conn.execute(
            "INSERT INTO creators (org_id, entity_id, name, created_at) VALUES (?, ?, ?, ?)",
            (org_id, entity_id, artist, NOW.isoformat()),
        ).lastrowid
    )
    item = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, title, views)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (creator_id, platform, title, f"https://youtu.be/{title[:8]}", title, views),
    ).lastrowid
    conn.commit()
    assert item is not None
    return item


# --- C1: table, one-time import ------------------------------------------------------------


def test_import_runs_once_for_a_new_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "internal_assets.yaml"
    path.write_text(YAML, encoding="utf-8")
    monkeypatch.setattr(internal_assets, "INTERNAL_ASSETS_PATH", path)
    old = sqlite3.connect(tmp_path / "before_138.db")
    old.row_factory = sqlite3.Row
    old.execute(
        "CREATE TABLE organizations (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
        " slug TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, pricing_rules_json TEXT)"
    )
    old.execute(
        "INSERT INTO organizations (name, slug, created_at) VALUES ('Demo', 'demo-org', 'x')"
    )
    old.commit()
    create_tables(old)
    rows = old.execute(
        "SELECT key, kind, name, price_eur, partners_json FROM own_assets"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("owned-event-fest", "owned_event", "Fest", 25000.0, '["Coca-Cola", "Lidl"]')
    ]
    old.execute("DELETE FROM own_assets")
    old.commit()
    create_tables(old)
    assert old.execute("SELECT COUNT(*) FROM own_assets").fetchone()[0] == 0
    old.close()


def test_import_survives_a_bad_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "internal_assets.yaml"
    path.write_text("demo-org: [unclosed", encoding="utf-8")
    monkeypatch.setattr(internal_assets, "INTERNAL_ASSETS_PATH", path)
    fresh = sqlite3.connect(tmp_path / "fresh.db")
    create_tables(fresh)
    assert fresh.execute("SELECT COUNT(*) FROM own_assets").fetchone()[0] == 0
    fresh.close()


def test_database_made_before_gets_asset_key(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "before_asset_key.db")
    old.execute(
        "CREATE TABLE placement_slots (id INTEGER PRIMARY KEY, production_id INTEGER NOT NULL,"
        " scene_number INTEGER NOT NULL, scene_heading TEXT NOT NULL, category TEXT NOT NULL,"
        " value_eur REAL NOT NULL)"
    )
    old.commit()
    create_tables(old)
    assert "asset_key" in {r[1] for r in old.execute("PRAGMA table_info(placement_slots)")}
    old.close()


def test_shipped_yaml_holds_the_two_festivals_and_no_placeholder() -> None:
    entries = load_internal_assets()["global-records-group"]
    assert [(e.kind, e.name) for e in entries] == [
        ("owned_event", "Beach, Please!"),
        ("owned_event", "NIBIRU"),
    ]
    assert not any("placeholder" in e.name.lower() for e in entries)


# --- C2: service ---------------------------------------------------------------------------


def test_create_update_delete_round_trip(conn: sqlite3.Connection, org: Organization) -> None:
    asset = add_asset(conn, org.id, "  Fest  ", 25000.004, [" Lidl ", "lidl", "eMAG", " "])
    assert (asset.name, asset.price_eur, asset.partners) == ("Fest", 25000.0, ["Lidl", "eMAG"])
    assert asset.key == f"asset-{asset.id}"
    changed = update_asset(conn, org.id, asset.id, OwnAssetUpdate(price_eur=30000))
    assert changed is not None and changed.price_eur == 30000.0
    assert delete_asset(conn, org.id, asset.id) is True
    assert delete_asset(conn, org.id, asset.id) is False


def test_a_track_keeps_no_partners_and_events_take_no_categories(
    conn: sqlite3.Connection, org: Organization
) -> None:
    track = add_asset(conn, org.id, "Song", 8000, ["Lidl"], "music_sync")
    assert track.partners == []
    with pytest.raises(AssetInvalid):
        update_asset(conn, org.id, track.id, OwnAssetUpdate(partners=["Lidl"]))
    with pytest.raises(AssetInvalid):
        update_asset(conn, org.id, track.id, OwnAssetUpdate(categories=["not_a_category"]))
    with_categories = update_asset(
        conn, org.id, track.id, OwnAssetUpdate(categories=["soft_drinks", "soft_drinks"])
    )
    assert with_categories is not None
    assert (with_categories.categories, with_categories.categories_source) == (
        ["soft_drinks"],
        "user",
    )
    event = add_asset(conn, org.id, "Fest")
    with pytest.raises(AssetInvalid):
        update_asset(conn, org.id, event.id, OwnAssetUpdate(categories=["soft_drinks"]))
    with pytest.raises(AssetInvalid):
        update_asset(conn, org.id, event.id, OwnAssetUpdate(name="   "))


def test_another_organization_cannot_touch_an_asset(
    conn: sqlite3.Connection, org: Organization
) -> None:
    asset = add_asset(conn, org.id, "Fest")
    other = create_org(conn, "Other Org")
    assert get_asset(conn, other.id, asset.id) is None
    assert update_asset(conn, other.id, asset.id, OwnAssetUpdate(name="Mine")) is None
    assert delete_asset(conn, other.id, asset.id) is False
    assert list_assets(conn, other.id) == []


def test_list_puts_events_before_tracks(conn: sqlite3.Connection, org: Organization) -> None:
    add_asset(conn, org.id, "Song", 8000, kind="music_sync")
    add_asset(conn, org.id, "Fest")
    assert [a.name for a in list_assets(conn, org.id)] == ["Fest", "Song"]


def test_track_needs_a_video_of_the_organization(
    conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other Org")
    theirs = add_video(conn, other.id, "Their Artist", "Their song", 10)
    tiktok = add_video(conn, org.id, "Our Artist", "Our clip", 10, platform="tiktok")
    ours = add_video(conn, org.id, "Our Artist", "Our song", 10)

    def track(item: int, kind: OwnAssetKind = "music_sync") -> AssetRow:
        data = OwnAssetCreate(kind=kind, name="Song", price_eur=8000, content_item_id=item)
        return create_asset(conn, org.id, data, NOW)

    with pytest.raises(AssetInvalid):
        track(theirs)
    with pytest.raises(AssetInvalid):
        track(tiktok)
    with pytest.raises(AssetInvalid):
        track(ours, "owned_event")
    saved = track(ours)
    assert saved.content_item_id == ours and saved.creator_id is not None
    with pytest.raises(AssetConflict):
        track(ours)
    assert len(list_assets(conn, org.id)) == 1


def test_candidates_are_label_videos_by_views(conn: sqlite3.Connection, org: Organization) -> None:
    small = add_video(conn, org.id, "DJ Project", "Another song", 1_000)
    big = add_video(conn, org.id, "DJ Project", "DJ Project feat. Andia - Slăbiciuni", 99_000)
    used = add_video(conn, org.id, "DJ Project", "Already a track", 50_000)
    add_video(conn, org.id, "Vlogger", "A vlog", 500_000, entity_kind="agency")
    other = create_org(conn, "Other Org")
    add_video(conn, other.id, "Their Artist", "Their song", 900_000)
    data = OwnAssetCreate(kind="music_sync", name="Taken", price_eur=8000, content_item_id=used)
    create_asset(conn, org.id, data, NOW)
    found = track_candidates(conn, org.id, "")
    assert [c.content_item_id for c in found] == [big, small]
    assert found[0].artist == "DJ Project" and found[0].views == 99_000
    assert [c.content_item_id for c in track_candidates(conn, org.id, "SLAB")] == [big]
    assert track_candidates(conn, org.id, "nothing like it") == []


def test_deleting_an_asset_keeps_saved_deals_loading(
    conn: sqlite3.Connection, org: Organization
) -> None:
    asset = add_asset(conn, org.id, "Fest")
    listed = InternalAsset(
        id=asset.key, kind="owned_event", name="Fest", description="d", price_eur=25000.0
    )
    tier2 = OfferTier(creators=[], slots=[], internal_assets=[listed], total_eur=25000.0)
    offer = save_offer(conn, org.id, sample_offer().model_copy(update={"tier2": tier2}))
    assert delete_asset(conn, org.id, asset.id)
    loaded = get_offer(conn, org.id, offer.id)
    assert loaded is not None and [a.id for a in loaded.tier2.internal_assets] == [asset.key]
    deals = holds.asset_deals(holds.org_deals(conn, org.id))
    assert [d.offer_id for d in deals[asset.key]] == [offer.id]


def test_scene_fits_read_internal_slots_with_their_key(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add_production(conn, org.id, "Film A")
    rows = [
        (pid, 3, "EXT. BEACH - DAY", "Fits the beach.", "asset-1", "draft", 0),
        (pid, 4, "INT. CLUB - NIGHT", "Rejected.", "asset-1", "rejected", 0),
        (pid, 5, "INT. BAR - NIGHT", "Unsafe.", "asset-1", "draft", 1),
        (pid, 6, "INT. ROOM - DAY", "No key.", None, "draft", 0),
    ]
    conn.executemany(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " fit_reason, asset_key, status, safety_flag, value_eur, is_internal, internal_kind)"
        " VALUES (?, ?, ?, 'owned_event', ?, ?, ?, ?, 25000, 1, 'owned_event')",
        rows,
    )
    other = create_org(conn, "Other Org")
    theirs = add_production(conn, other.id, "Their Film")
    conn.execute(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " asset_key, value_eur, is_internal) VALUES (?, 1, 'X', 'owned_event', 'asset-1', 1, 1)",
        (theirs,),
    )
    conn.commit()
    fits = scene_fits(conn, org.id)
    assert list(fits) == ["asset-1"]
    [fit] = fits["asset-1"]
    assert (fit.production_title, fit.scene_number, fit.scene_heading, fit.reason) == (
        "Film A",
        3,
        "EXT. BEACH - DAY",
        "Fits the beach.",
    )


# --- review fixes (#150) ---------------------------------------------------------------------


def test_a_deleted_assets_key_is_never_handed_out_again(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_asset(conn, org.id, "First")
    newest = add_asset(conn, org.id, "Newest")
    assert delete_asset(conn, org.id, newest.id)
    replacement = add_asset(conn, org.id, "Replacement")
    assert replacement.key != newest.key and replacement.id != newest.id
    deals = holds.asset_deals(holds.org_deals(conn, org.id))
    assert (
        deals.get(replacement.key, []) == []
        and scene_fits(conn, org.id).get(replacement.key, []) == []
    )


def test_a_table_without_autoincrement_is_rebuilt_with_its_rows(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "before_autoincrement.db")
    old.row_factory = sqlite3.Row
    create_tables(old)
    old.execute("INSERT INTO organizations (name, slug, created_at) VALUES ('Demo', 'd', 'x')")
    sql = old.execute("SELECT sql FROM sqlite_master WHERE name = 'own_assets'").fetchone()[0]
    old.execute("DROP TABLE own_assets")
    old.execute(sql.replace(" AUTOINCREMENT", ""))
    old.execute(
        "INSERT INTO own_assets (org_id, key, kind, name, price_eur, created_at)"
        " VALUES (1, 'asset-1', 'owned_event', 'Fest', 10, 'x')"
    )
    old.commit()
    create_tables(old)
    assert (
        "AUTOINCREMENT"
        in old.execute("SELECT sql FROM sqlite_master WHERE name = 'own_assets'").fetchone()[0]
    )
    old.execute("DELETE FROM own_assets")
    old.execute(
        "INSERT INTO own_assets (org_id, key, kind, name, price_eur, created_at)"
        " VALUES (1, 'x', 'owned_event', 'New', 10, 'x')"
    )
    assert old.execute("SELECT id FROM own_assets").fetchone()[0] == 2
    old.close()


def test_the_database_refuses_a_second_track_for_one_video(
    conn: sqlite3.Connection, org: Organization
) -> None:
    video = add_video(conn, org.id, "DJ Project", "A song", 10)
    data = OwnAssetCreate(kind="music_sync", name="Song", price_eur=8000, content_item_id=video)
    create_asset(conn, org.id, data, NOW)
    # What a second POST that passed the check at the same moment would run.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO own_assets (org_id, key, kind, name, price_eur, content_item_id,"
            " created_at) VALUES (?, 'z', 'music_sync', 'Song', 1, ?, 'x')",
            (org.id, video),
        )
    # Two events with no video are fine.
    add_asset(conn, org.id, "A")
    add_asset(conn, org.id, "B")


def test_a_track_takes_a_label_roster_video_only(
    conn: sqlite3.Connection, org: Organization
) -> None:
    vlog = add_video(conn, org.id, "Vlogger", "A vlog", 500, entity_kind="agency")
    data = OwnAssetCreate(kind="music_sync", name="Song", price_eur=8000, content_item_id=vlog)
    with pytest.raises(AssetInvalid):
        create_asset(conn, org.id, data, NOW)
    competitor = add_video(conn, org.id, "Rival", "Rival song", 5)
    conn.execute("UPDATE creators SET is_roster = 0 WHERE name = 'Rival'")
    conn.commit()
    data = data.model_copy(update={"content_item_id": competitor})
    with pytest.raises(AssetInvalid):
        create_asset(conn, org.id, data, NOW)


def test_a_candidate_with_unknown_views_keeps_none(
    conn: sqlite3.Connection, org: Organization
) -> None:
    video = add_video(conn, org.id, "DJ Project", "Unknown views", 0)
    conn.execute("UPDATE content_items SET views = NULL WHERE id = ?", (video,))
    conn.commit()
    (found,) = track_candidates(conn, org.id, "")
    assert found.views is None
