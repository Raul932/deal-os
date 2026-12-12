import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate
from app.services.orgs import add_creator, create_org
from scripts import analyze_script
from scripts.seed_org import DEMO_ORG_NAME
from tests.test_production_graph import FOOD, BatchFake, spot

SCRIPT_A = Path(__file__).parent / "fixtures" / "scripts" / "script_a.txt"


@pytest.fixture(autouse=True)
def no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analyze_script, "load_env", lambda: None)


def test_cli_prints_priced_slots(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    ana, _ = add_creator(conn, demo.id, CreatorCreate(name="Ana Popescu"))
    conn.execute("UPDATE creators SET median_views_10 = 1320141 WHERE id = ?", (ana.id,))
    conn.commit()
    anda_food = FOOD | {"character": "ANDA"}
    gas = spot(5, ["Dragoș oprește la o benzinărie."], category="cars")
    fake = BatchFake([anda_food, gas], unsafe={5: "Drunk driving"})

    code = analyze_script.main(
        [str(SCRIPT_A), "--type", "film", "--cast", "ANDA=ana popescu"], client=fake
    )

    out = capsys.readouterr().out
    assert code == 0, out
    assert "7 scenes (regex)" in out
    assert "scene 5: UNSAFE: Drunk driving" in out
    assert "food_delivery" in out and "Am comandat mic dejun din aplicație." in out
    assert "€15960.42 = 6000 × 2.0 × 1.33003525" in out
    assert "dropped: 1" in out


def test_cli_unknown_creator_exits_2(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    create_org(conn, DEMO_ORG_NAME)
    code = analyze_script.main(
        [str(SCRIPT_A), "--type", "film", "--cast", "ANDA=Nobody"], client=BatchFake([])
    )
    assert code == 2
    assert "unknown creator: Nobody" in capsys.readouterr().out


def test_cli_unknown_org_exits_2(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    code = analyze_script.main([str(SCRIPT_A), "--org", "nope"], client=BatchFake([]))
    assert code == 2
    assert "unknown organization: nope" in capsys.readouterr().out
