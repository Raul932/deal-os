import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services.creators import parse_audience
from app.services.orgs import add_creator
from app.services.verified_audience import audience_from_reports, save_verified_audience
from scripts import import_analytics
from tests.test_studio_import import AGE, GEO


def creator_id(conn: sqlite3.Connection, org: Organization) -> int:
    return add_creator(conn, org.id, CreatorCreate(name="Ana"))[0].id


def write(tmp_path: Path) -> list[Path]:
    age, geo = tmp_path / "age.csv", tmp_path / "geo.csv"
    age.write_text(AGE, encoding="utf-8")
    geo.write_text(GEO, encoding="utf-8")
    return [age, geo]


def test_import_analytics_writes_imported_audience(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    cid = creator_id(conn, org)
    audience, previous = import_analytics.import_analytics(conn, cid, write(tmp_path))
    assert previous is None
    row = conn.execute(
        "SELECT verified_audience_json, audience_source FROM creators WHERE id = ?", (cid,)
    ).fetchone()
    stored = parse_audience(row["verified_audience_json"], "verified")
    assert stored is not None and stored.verified_via == "import"
    assert stored == audience
    assert row["audience_source"] == "verified"
    assert conn.execute("SELECT COUNT(*) FROM platform_connections").fetchone()[0] == 0


def test_import_replaces_oauth_data_and_reports_it(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    cid = creator_id(conn, org)
    oauth = audience_from_reports([("age18-24", "female", 1.0)], [("RO", 1)], "oauth")
    assert oauth is not None
    save_verified_audience(conn, cid, oauth)
    _, previous = import_analytics.import_analytics(conn, cid, write(tmp_path))
    assert previous == "oauth"


def test_cli_prints_summary(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cid = creator_id(conn, org)
    monkeypatch.setattr(import_analytics, "load_env", lambda: None)
    paths = [str(p) for p in write(tmp_path)]
    assert import_analytics.main(["--creator-id", str(cid), *paths]) == 0
    assert f"Imported audience for creator {cid} (13-17: 10.0%)" in capsys.readouterr().out


def test_cli_unknown_creator_exits_1(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(import_analytics, "load_env", lambda: None)
    paths = [str(p) for p in write(tmp_path)]
    assert import_analytics.main(["--creator-id", "999", *paths]) == 1


def test_cli_import_error_exits_1(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cid = creator_id(conn, org)
    monkeypatch.setattr(import_analytics, "load_env", lambda: None)
    geo = tmp_path / "geo.csv"
    geo.write_text(GEO, encoding="utf-8")
    assert import_analytics.main(["--creator-id", str(cid), str(geo)]) == 1
