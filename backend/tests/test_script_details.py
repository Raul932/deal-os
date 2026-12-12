"""The details read from an uploaded script (#116): title, type and the production company."""

import sqlite3
from pathlib import Path

from app.models.schemas import EntityCreate, Organization
from app.services.orgs import add_entity
from app.services.productions import default_entity_id, initial_type, script_title

SCRIPTS = Path(__file__).parent / "fixtures" / "scripts"
SCRIPT_A = (SCRIPTS / "script_a.txt").read_text(encoding="utf-8")
SCRIPT_B = (SCRIPTS / "script_b.txt").read_text(encoding="utf-8")


def test_title_is_the_first_line_in_sentence_case_when_all_capitals() -> None:
    assert script_title(SCRIPT_A, "script_a.txt") == "Weekend la mare"


def test_a_mixed_case_first_line_is_kept_as_written() -> None:
    assert (
        script_title(SCRIPT_B, "x.txt")
        == "100 DE LEI, 24 DE ORE — Episodul 4: „Drumul spre festival”"
    )


def test_a_heading_or_a_page_number_first_gives_the_file_name() -> None:
    assert script_title("1. INT. ROOM - DAY\nHello.", "weekend_la_mare_v2.pdf") == (
        "weekend la mare v2"
    )
    assert script_title("12\n\n1. INT. ROOM - DAY\nHello.", "draft.pdf") == "draft"


def test_no_file_name_and_no_title_line() -> None:
    assert script_title("1. INT. ROOM - DAY\nHello.", None) == "Untitled script"


def test_a_line_too_long_for_a_title_gives_the_file_name() -> None:
    assert script_title("A" * 30 + " " + "b" * 100, "long--name__here.txt") == "long name here"


def test_a_screenplay_is_a_film_and_an_outline_waits_for_the_model() -> None:
    assert initial_type(SCRIPT_A) == ("film", "detected")
    assert initial_type(SCRIPT_B) == ("youtube_show", "pending")


def test_the_only_production_company_makes_the_script(
    conn: sqlite3.Connection, org: Organization
) -> None:
    assert default_entity_id(conn, org.id) is None
    add_entity(conn, org.id, EntityCreate(name="Label", kind="label"))
    company, _ = add_entity(conn, org.id, EntityCreate(name="Vidra", kind="production_company"))
    assert default_entity_id(conn, org.id) == company.id
    add_entity(conn, org.id, EntityCreate(name="Second", kind="production_company"))
    assert default_entity_id(conn, org.id) is None
