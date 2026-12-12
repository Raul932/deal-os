import sqlite3
from pathlib import Path

import pytest

from app.models.db import TABLES, create_tables
from scripts import create_db


def test_creates_the_eleven_tables(conn: sqlite3.Connection) -> None:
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
        "offers",
    )


@pytest.mark.parametrize(
    "table", ["creators", "sponsor_catalog", "productions", "campaigns", "offers"]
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
