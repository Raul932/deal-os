import json
import sqlite3

import pytest

from app.models.schemas import Organization
from app.services.brand_contacts import best_contact, contacts_file
from scripts import import_contacts as cli


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_env", lambda: None)


def test_cli_imports_the_file_and_reports_warnings(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    path = contacts_file()
    path.parent.mkdir(parents=True)
    good = {
        "brand": "Lidl",
        "handles": ["lidlromania"],
        "value": "presa@lidl.ro",
        "kind": "generic",
        "sourceUrl": "https://corporate.lidl.ro/presa",
        "foundAt": "2026-12-12",
    }
    bad = {**good, "value": "x@lidl.ro", "sourceUrl": "https://ro.linkedin.com/in/x"}
    path.write_text(json.dumps([good, bad]), encoding="utf-8")
    assert cli.main(["--org", org.slug]) == 0
    out = capsys.readouterr().out
    assert "contacts imported: 1" in out
    assert "LinkedIn" in out
    assert best_contact(conn, org.id, "Lidl") is not None


def test_cli_unknown_org_exits_1(conn: sqlite3.Connection) -> None:
    assert cli.main(["--org", "nope"]) == 1
