import sqlite3

import pytest

from app.services.ledger import VisualReport, VisualRow
from scripts import contact_sheets
from scripts.seed_org import seed_demo_org

FRAME = "media/sheets/tiktok-7/frame_4.jpg"
URL = "https://www.tiktok.com/@selly/video/7"
BROKEN = "https://www.tiktok.com/@selly/video/8"


def test_cli_prints_sections(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_demo_org(conn)
    asked: list[tuple[int, bool]] = []

    def fake(conn: sqlite3.Connection, org_id: int, creator_id: int, **kw: object) -> VisualReport:
        asked.append((creator_id, bool(kw.get("refresh"))))
        row = VisualRow(
            "Selly",
            "Coca-Cola",
            "organic_visual",
            0.9,
            "2026-12-01T10:00:00+00:00",
            URL,
            45,
            FRAME,
            "red can [logo, tile 4, 0:45]",
        )
        return VisualReport(
            "Selly", 2, 1, 1, 0, [row], [(URL, "Nike")], [(BROKEN, "video download failed")]
        )

    monkeypatch.setattr(contact_sheets, "detect_visual_creator", fake)
    assert contact_sheets.main(["Selly", "--refresh"]) == 1  # a post failed
    out = capsys.readouterr().out
    assert "Selly: scanned 2, sheets 1, written 1, removed 0" in out
    assert out.index("VISUAL") < out.index(FRAME)
    assert "0:45" in out
    assert out.index("UNKNOWN BRANDS") < out.index("Nike")
    assert out.index("FAILED") < out.index(BROKEN)
    assert "visual_overrides.csv" in out.splitlines()[-1]
    assert len(asked) == 1 and asked[0][1] is True


def test_cli_unknown_org_returns_2(conn: sqlite3.Connection) -> None:
    assert contact_sheets.main(["--org", "no-such-org"]) == 2
    seed_demo_org(conn)
    assert contact_sheets.main(["Nobody"]) == 2


def test_cli_one_creator_raising_does_not_stop_the_others(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:  # I4
    seed_demo_org(conn)
    seen: list[int] = []

    def fake(conn: sqlite3.Connection, org_id: int, creator_id: int, **kw: object) -> VisualReport:
        seen.append(creator_id)
        if len(seen) == 1:
            raise RuntimeError("boom")
        return VisualReport(f"creator {creator_id}", 1, 1, 0, 0)

    monkeypatch.setattr(contact_sheets, "detect_visual_creator", fake)
    assert contact_sheets.main([]) == 1
    out = capsys.readouterr().out
    assert len(seen) > 1
    assert "RuntimeError: boom" in out and "creator" in out


def test_cli_clean_run_exits_0(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_demo_org(conn)

    def fake(conn: sqlite3.Connection, org_id: int, creator_id: int, **kw: object) -> VisualReport:
        return VisualReport("Selly", 1, 1, 0, 0)

    monkeypatch.setattr(contact_sheets, "detect_visual_creator", fake)
    assert contact_sheets.main(["Selly"]) == 0
