import sqlite3
from pathlib import Path

import pytest

from app.models.db import SCHEMA, TABLES, create_tables
from scripts import create_db


def test_creates_the_tables(conn: sqlite3.Connection) -> None:
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(TABLES) <= names
    assert TABLES == (
        "organizations",
        "entities",
        "creators",
        "platform_connections",
        "content_items",
        "brand_exposures",
        "sponsor_catalog",
        "productions",
        "placement_slots",
        "campaigns",
        "opportunities",
        "offers",
        "offer_events",
        "slot_releases",
        "own_assets",
        "watch_candidates",
        "watch_reasons",
    )


@pytest.mark.parametrize(
    "table", ["creators", "sponsor_catalog", "productions", "campaigns", "opportunities", "offers"]
)
def test_org_scoped_tables_have_org_id(conn: sqlite3.Connection, table: str) -> None:
    assert "org_id" in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_creators_index_status_defaults_to_pending(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO organizations (name, slug, created_at) VALUES ('O', 'o', '2026-12-12')"
    )
    conn.execute(
        "INSERT INTO creators (org_id, name, is_roster, created_at) "
        "VALUES (1, 'C', 1, '2026-12-12')"
    )
    assert conn.execute("SELECT index_status FROM creators").fetchone()[0] == "pending"


def test_create_tables_is_idempotent(conn: sqlite3.Connection) -> None:
    create_tables(conn)
    create_tables(conn)


def test_create_db_script_writes_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    create_db.main()
    assert (tmp_path / "deal_os.db").is_file()


def test_foreign_keys_are_enforced(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO entities (org_id, name, kind) VALUES (999, 'x', 'label')")


def test_content_items_has_hashtags_json(conn: sqlite3.Connection) -> None:
    columns = {r["name"]: r for r in conn.execute("PRAGMA table_info(content_items)")}
    assert "hashtags_json" in columns
    assert columns["hashtags_json"]["dflt_value"] == "'[]'"


def test_create_tables_adds_missing_columns(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "old.db")
    old.row_factory = sqlite3.Row
    old.execute(
        "CREATE TABLE content_items (id INTEGER PRIMARY KEY, creator_id INTEGER NOT NULL,"
        " platform TEXT NOT NULL, external_id TEXT NOT NULL, url TEXT NOT NULL)"
    )
    old.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url)"
        " VALUES (1, 'youtube', 'v1', 'u')"
    )
    old.commit()
    create_tables(old)
    row = old.execute("SELECT external_id, hashtags_json FROM content_items").fetchone()
    assert (row["external_id"], row["hashtags_json"]) == ("v1", "[]")
    old.close()


def test_detector_column_and_index(conn: sqlite3.Connection, tmp_path: Path) -> None:
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(brand_exposures)")}
    assert "detector" in columns

    old = sqlite3.connect(tmp_path / "old_exposures.db")
    old.row_factory = sqlite3.Row
    old.execute(
        "CREATE TABLE brand_exposures (id INTEGER PRIMARY KEY, creator_id INTEGER NOT NULL,"
        " content_item_id INTEGER, brand TEXT NOT NULL, category TEXT NOT NULL,"
        " exposure_type TEXT NOT NULL, severity TEXT, timestamp_sec INTEGER,"
        " evidence_url TEXT, evidence_frame_path TEXT, matched_text TEXT, confidence REAL,"
        " posted_at TEXT NOT NULL)"
    )
    old.commit()
    create_tables(old)
    columns = {r["name"] for r in old.execute("PRAGMA table_info(brand_exposures)")}
    assert "detector" in columns
    indexes = {r["name"] for r in old.execute("PRAGMA index_list(brand_exposures)")}
    assert "ux_exposure_detector" in indexes
    old.close()


def test_old_offers_table_gets_the_offer_columns(tmp_path: Path) -> None:
    """The demo database was made before `offers` had its category and JSON columns (#11)."""
    from app.services.offers import get_offer, save_offer
    from app.services.orgs import create_org
    from tests.test_offers import sample_offer

    old = sqlite3.connect(tmp_path / "old_offers.db")
    old.row_factory = sqlite3.Row
    old.execute(
        "CREATE TABLE offers (id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL, source TEXT NOT"
        " NULL, brand TEXT NOT NULL, parsed_brief_json TEXT, tier1_json TEXT, tier2_json TEXT,"
        " total_eur REAL, share_token TEXT UNIQUE, created_at TEXT NOT NULL)"
    )
    old.commit()
    create_tables(old)
    org = create_org(old, "Old Org")
    saved = save_offer(old, org.id, sample_offer())
    assert get_offer(old, org.id, saved.id) == saved
    old.close()


def test_old_slots_table_gets_offer_ids(tmp_path: Path) -> None:
    """The demo database was made before `placement_slots` had `offer_ids_json` (#25)."""
    old = sqlite3.connect(tmp_path / "old_slots.db")
    old.row_factory = sqlite3.Row
    old.executescript(SCHEMA.replace(",\n    offer_ids_json TEXT NOT NULL DEFAULT '[]'", ""))
    assert "offer_ids_json" not in {r[1] for r in old.execute("PRAGMA table_info(placement_slots)")}
    create_tables(old)
    columns = {r["name"]: r for r in old.execute("PRAGMA table_info(placement_slots)")}
    assert columns["offer_ids_json"]["dflt_value"] == "'[]'"
    old.close()


def test_watch_reason_rejects_blank_evidence(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO organizations (name, slug, created_at) VALUES ('O', 'o', '2026-12-12')"
    )
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, first_seen, last_seen)"
        " VALUES (1, 'X', 'tiktok', '2026-12-12', '2026-12-12')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO watch_reasons"
            " (candidate_id, source, subject, text, evidence_url, seen_on)"
            " VALUES (1, 'paid_post', 'eMAG', 'Paid post for eMAG on 2026-12-12', '  ',"
            " '2026-12-12')"
        )


def test_create_tables_adds_url_analyses(conn: sqlite3.Connection) -> None:
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(url_analyses)")]
    assert columns == [
        "id",
        "org_id",
        "url",
        "platform",
        "external_id",
        "creator_id",
        "result_json",
        "created_at",
        "poster_json",
    ]


# --- #182: sponsor_catalog.added_by_user ---------------------------------------------------

OLD_SPONSOR_CATALOG = (
    "CREATE TABLE sponsor_catalog (id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL,"
    " brand TEXT NOT NULL, category TEXT NOT NULL,"
    " competitors_json TEXT NOT NULL DEFAULT '[]',"
    " adjacent_categories_json TEXT NOT NULL DEFAULT '[]',"
    " cooldown_days INTEGER NOT NULL DEFAULT 60, budget_tier TEXT NOT NULL DEFAULT 'mid',"
    " age_restriction TEXT, is_ecosystem_partner INTEGER NOT NULL DEFAULT 0,"
    " name_variants_json TEXT NOT NULL DEFAULT '[]', target_audience TEXT, notes TEXT,"
    " UNIQUE (org_id, brand))"
)


def _old_catalog(path: Path) -> sqlite3.Connection:
    """A database made before #182: two catalog rows, Pepsi (in `brands.csv`) and FOREO (not)."""
    old = sqlite3.connect(path)
    old.row_factory = sqlite3.Row
    old.execute(OLD_SPONSOR_CATALOG)
    old.executemany(
        "INSERT INTO sponsor_catalog (org_id, brand, category) VALUES (1, ?, ?)",
        [("Pepsi", "soft_drinks"), ("FOREO", "beauty")],
    )
    old.commit()
    return old


def _marks(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT brand, added_by_user FROM sponsor_catalog")
    return {r["brand"]: r["added_by_user"] for r in rows}


def test_new_db_has_added_by_user(conn: sqlite3.Connection) -> None:
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(sponsor_catalog)")}
    assert "added_by_user" in columns


def test_backfill_marks_brands_outside_the_seed_file(tmp_path: Path) -> None:
    old = _old_catalog(tmp_path / "old_catalog.db")
    create_tables(old)
    assert _marks(old) == {"Pepsi": 0, "FOREO": 1}
    old.close()


def test_backfill_runs_once(tmp_path: Path) -> None:
    old = _old_catalog(tmp_path / "old_catalog.db")
    create_tables(old)
    old.execute("UPDATE sponsor_catalog SET added_by_user = 0 WHERE brand = 'FOREO'")
    old.commit()
    create_tables(old)
    assert _marks(old) == {"Pepsi": 0, "FOREO": 0}
    old.close()


def test_backfill_compares_names_without_case_or_diacritics(tmp_path: Path) -> None:  # #182 S1
    old = _old_catalog(tmp_path / "old_catalog.db")
    old.execute("UPDATE sponsor_catalog SET brand = 'PEPSI' WHERE brand = 'Pepsi'")
    old.execute(
        "INSERT INTO sponsor_catalog (org_id, brand, category)"
        " VALUES (1, 'Cöca-Cola', 'soft_drinks')"
    )
    old.commit()
    create_tables(old)
    assert _marks(old) == {"PEPSI": 0, "FOREO": 1, "Cöca-Cola": 0}
    old.close()
