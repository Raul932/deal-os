import sqlite3

import pytest

from app.models.schemas import Organization
from app.services.llm import Tier
from scripts import cluster_campaigns as cli
from tests.test_llm import FakeClient
from tests.test_radar import TODAY, creator, paid
from tests.test_radar_graph import ANSWER, NoKey, seed_wolt_campaign


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setattr(cli, "today", lambda: TODAY)

    def fast(tier: Tier) -> FakeClient:
        return FakeClient([ANSWER] * 4)

    monkeypatch.setattr(cli, "client_for", fast)


def test_cli_prints_campaigns_and_post_urls(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_wolt_campaign(conn, org)
    assert cli.main(["--org", org.slug]) == 0
    out = capsys.readouterr().out
    assert "exposures scanned 2, campaigns 1, opportunities 2" in out
    assert "Wolt · food_delivery · 2026-12-02 → 2026-12-08 · 2 creators" in out
    assert "(estimate)" in out
    assert "Late-night food" in out
    urls = [r["url"] for r in conn.execute("SELECT url FROM content_items ORDER BY id")]
    assert len(urls) == 2 and all(u in out for u in urls)
    assert "Glovo" in out and "Bolt Food" in out


def test_cli_window_days_override(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    ana = creator(conn, org, "Ana", 1000)
    bogdan = creator(conn, org, "Bogdan", 1000)
    paid(conn, ana, 120, 1000)
    paid(conn, bogdan, 115, 1000)
    assert cli.main(["--org", org.slug]) == 0
    assert "campaigns 0," in capsys.readouterr().out
    assert cli.main(["--org", org.slug, "--window-days", "180"]) == 0
    assert "campaigns 1," in capsys.readouterr().out


def test_cli_unknown_org_exits_1(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--org", "nope"]) == 1
    assert "unknown organization: nope" in capsys.readouterr().out


def test_cli_llm_error_exits_1(
    conn: sqlite3.Connection,
    org: Organization,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_wolt_campaign(conn, org)

    def no_key(tier: Tier) -> NoKey:
        return NoKey()

    monkeypatch.setattr(cli, "client_for", no_key)
    assert cli.main(["--org", org.slug]) == 1
    assert "GEMINI_API_KEY is not set" in capsys.readouterr().out


def test_cli_does_not_change_the_stored_feed_unless_saved(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_wolt_campaign(conn, org)
    assert cli.main(["--org", org.slug]) == 0
    assert "dry run, feed not changed" in capsys.readouterr().out
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
    assert cli.main(["--org", org.slug, "--save"]) == 0
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
