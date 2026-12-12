from pathlib import Path

from app.services.scenes import normalize_ws, split_by_headings

SCRIPTS = Path(__file__).parent / "fixtures" / "scripts"
SCRIPT_A = (SCRIPTS / "script_a.txt").read_text(encoding="utf-8")
SCRIPT_B = (SCRIPTS / "script_b.txt").read_text(encoding="utf-8")


def test_split_script_a_into_seven_scenes() -> None:
    scenes = split_by_headings(SCRIPT_A)
    assert [s.scene_number for s in scenes] == [1, 2, 3, 4, 5, 6, 7]
    assert scenes[0].heading == "INT. APARTAMENT STUDENȚESC — DIMINEAȚĂ"
    assert scenes[4].heading == "INT. MAȘINA LUI DRAGOȘ — NOAPTE"
    assert "WEEKEND LA MARE" not in scenes[0].text  # title lines are not a scene
    assert scenes[0].text.startswith("Un apartament cu două camere")
    assert scenes[6].text.rstrip().endswith("FADE OUT.")


def test_split_regex_crlf() -> None:
    crlf = split_by_headings(SCRIPT_A.replace("\n", "\r\n"))
    assert [s.heading for s in crlf] == [s.heading for s in split_by_headings(SCRIPT_A)]
    assert all("\r" not in s.text for s in crlf)


def test_split_accepts_int_ext_and_unnumbered_headings() -> None:
    text = "INT./EXT. MAȘINĂ — ZI\nA.\n\nEXT. PLAJĂ — NOAPTE\nB.\n"
    scenes = split_by_headings(text)
    assert [(s.scene_number, s.heading) for s in scenes] == [
        (1, "INT./EXT. MAȘINĂ — ZI"),
        (2, "EXT. PLAJĂ — NOAPTE"),
    ]
    assert [s.text for s in scenes] == ["A.", "B."]


def test_split_outline_has_no_headings() -> None:
    assert split_by_headings(SCRIPT_B) == []


def test_normalize_ws_collapses_runs() -> None:
    assert normalize_ws("  a\n  b\t\tc \r\n") == "a b c"
