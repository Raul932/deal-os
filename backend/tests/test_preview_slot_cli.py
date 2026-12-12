import sqlite3
from pathlib import Path

import pytest

from app.services.orgs import create_org
from app.services.slots import save_analysis
from scripts import preview_slot
from scripts.seed_org import DEMO_ORG_NAME
from tests.test_previews import FakeImages, png
from tests.test_slots_service import DRINK, SCENES_A, production


@pytest.fixture(autouse=True)
def no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preview_slot, "load_env", lambda: None)


def test_cli_prints_timing_and_url(
    conn: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    pid = production(conn, demo)
    save_analysis(conn, pid, SCENES_A, [DRINK])
    sid = conn.execute("SELECT id FROM placement_slots").fetchone()[0]
    (tmp_path / "packshots").mkdir()
    (tmp_path / "packshots" / "pepsi.png").write_bytes(png("red", (40, 40)))
    fake = FakeImages()
    args = ["--slot", str(sid), "--brand", "Pepsi", "--variant", "hero"]

    assert preview_slot.main(args, client=fake) == 0
    out = capsys.readouterr().out
    assert f"preview slot={sid} brand=Pepsi variant=hero took " in out
    assert "cached=False" in out
    assert f"http://localhost:8000/media/previews/slot-{sid}-pepsi-hero.png" in out

    assert preview_slot.main(args, client=fake) == 0
    assert "cached=True" in capsys.readouterr().out
    assert len(fake.calls) == 1


def test_cli_missing_packshot_exits_1(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    pid = production(conn, demo)
    save_analysis(conn, pid, SCENES_A, [DRINK])
    sid = conn.execute("SELECT id FROM placement_slots").fetchone()[0]
    code = preview_slot.main(["--slot", str(sid), "--brand", "Fanta"], client=FakeImages())
    assert code == 1
    assert "error 422: No packshot for Fanta" in capsys.readouterr().out
