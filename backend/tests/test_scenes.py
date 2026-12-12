from pathlib import Path

import pymupdf
import pytest

from app.services.pdf import MAX_PDF_BYTES
from app.services.scenes import ScriptFileError, normalize_ws, script_text, split_by_headings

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


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    page.insert_text((72, 72), text)  # pyright: ignore[reportUnknownMemberType]
    data: bytes = doc.tobytes()  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    doc.close()
    return data


def test_script_text_reads_utf8_and_pdf() -> None:
    assert script_text(SCRIPT_A.encode("utf-8")) == SCRIPT_A
    assert "INT. ROOM" in script_text(make_pdf("1. INT. ROOM - DAY\nHello."))


@pytest.mark.parametrize(
    ("data", "status"),
    [
        (b"\xff\xfe\x00garbage", 415),
        (b"%PDF-1.4 broken", 415),
        (b"  \n\t", 422),
        (b"x" * (MAX_PDF_BYTES + 1), 413),
    ],
)
def test_script_text_errors(data: bytes, status: int) -> None:
    with pytest.raises(ScriptFileError) as error:
        script_text(data)
    assert error.value.status == status
