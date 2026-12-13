import csv
import inspect
import shutil
import sqlite3
from pathlib import Path

import pytest

from app.config import SEED_DIR
from app.services.orgs import get_org_by_slug
from app.services.own_assets import delete_asset, list_assets
from scripts import seed_org
from scripts.seed_org import seed_demo_org

WATCHLIST_HEADER = (
    "name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,instagram_handle,notes\n"
)


def csv_rows(name: str) -> int:
    with (SEED_DIR / name).open(encoding="utf-8", newline="") as f:
        return sum(1 for _ in csv.DictReader(f))


def seeded_creators() -> int:
    """Roster rows plus watchlist rows: the two files name different people."""
    return csv_rows("creators.csv") + csv_rows("watchlist.csv")


def count(conn: sqlite3.Connection, table: str, org_id: int) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE org_id = ?", (org_id,)).fetchone()[0]


def copy_seed(target: Path) -> None:
    for name in ("creators.csv", "brands.csv"):
        shutil.copy(SEED_DIR / name, target / name)


def test_seed_counts_equal_the_csv_rows(conn: sqlite3.Connection) -> None:  # AC 5
    seed_demo_org(conn)
    org = get_org_by_slug(conn, "global-records-group")
    assert org is not None and org.name == "Global Records Group"
    assert count(conn, "creators", org.id) == seeded_creators()
    watch = conn.execute(
        "SELECT COUNT(*) FROM creators WHERE org_id = ? AND is_roster = 0", (org.id,)
    ).fetchone()[0]
    assert watch == csv_rows("watchlist.csv")
    assert count(conn, "sponsor_catalog", org.id) == csv_rows("brands.csv")
    names = {
        r["name"]: r["kind"]
        for r in conn.execute("SELECT name, kind FROM entities WHERE org_id = ?", (org.id,))
    }
    assert names == {
        "Global Records": "label",
        "Selly Media Network": "agency",
        "Vidra Productions": "production_company",
    }


def test_missing_watchlist_does_not_fail(conn: sqlite3.Connection, tmp_path: Path) -> None:
    copy_seed(tmp_path)  # AC 6
    assert seed_demo_org(conn, tmp_path)["watchlist"] is None


def test_watchlist_rows_are_not_roster(conn: sqlite3.Connection, tmp_path: Path) -> None:
    copy_seed(tmp_path)  # AC 6
    (tmp_path / "watchlist.csv").write_text(
        WATCHLIST_HEADER + "Outside One,,true,,,,,\n", encoding="utf-8"
    )
    watchlist = seed_demo_org(conn, tmp_path)["watchlist"]
    assert watchlist is not None and watchlist.created == 1
    row = conn.execute("SELECT is_roster FROM creators WHERE name = 'Outside One'").fetchone()
    assert row[0] == 0


def test_seed_twice_keeps_the_counts(conn: sqlite3.Connection) -> None:  # Review Focus 3
    seed_demo_org(conn)
    seed_demo_org(conn)
    assert conn.execute("SELECT COUNT(*) FROM organizations").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM creators").fetchone()[0] == seeded_creators()
    assert conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 3


def test_seed_script_contains_no_sql() -> None:  # AC 7
    source = inspect.getsource(seed_org)
    assert "execute" not in source and "INSERT" not in source.upper()


def test_main_prints_the_org_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    seed_org.main()
    out = capsys.readouterr().out
    assert "Demo organization id: 1 (send it as X-Org-Id)" in out
    assert f"watchlist: created {csv_rows('watchlist.csv')}, updated 0, skipped 0" in out


def test_a_new_demo_org_gets_the_festivals_once(conn: sqlite3.Connection) -> None:
    """The tables exist before the organization, so the seed imports its events (#138)."""
    seed_demo_org(conn)
    org = get_org_by_slug(conn, "global-records-group")
    assert org is not None
    names = [a.name for a in list_assets(conn, org.id)]
    assert names == ["Beach, Please!", "NIBIRU"]
    delete_asset(conn, org.id, list_assets(conn, org.id)[0].id)
    seed_demo_org(conn)
    assert [a.name for a in list_assets(conn, org.id)] == ["NIBIRU"]


def test_seed_brands_are_market_brands(conn: sqlite3.Connection) -> None:  # #182
    seed_demo_org(conn)
    marked = conn.execute("SELECT COUNT(*) FROM sponsor_catalog WHERE added_by_user = 1")
    assert marked.fetchone()[0] == 0
