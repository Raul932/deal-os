import json
import sqlite3
from datetime import date
from pathlib import Path

from app.config import data_dir
from app.models.db import create_tables
from app.models.schemas import Organization, SponsorCreate
from app.services.brand_contacts import (
    best_contact,
    contact_channel,
    contacts_file,
    import_contacts,
    import_contacts_file,
    normalise_contact,
    set_status,
)
from app.services.cache import JsonValue
from app.services.orgs import add_sponsor, create_org


def row(**over: JsonValue) -> dict[str, JsonValue]:
    base: dict[str, JsonValue] = {
        "brand": "Lidl",
        "handles": ["lidlromania"],
        "value": "presa@lidl.ro",
        "kind": "generic",
        "sourceUrl": "https://corporate.lidl.ro/presa",
        "foundAt": "2026-12-12",
    }
    return {**base, **over}


def load(conn: sqlite3.Connection, org: Organization, *items: dict[str, JsonValue]) -> list[str]:
    warnings: list[str] = []
    import_contacts(conn, org.id, list(items), warnings)
    return warnings


def test_import_writes_unverified_rows(conn: sqlite3.Connection, org: Organization) -> None:
    assert load(conn, org, row()) == []
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    assert (contact.value, contact.kind, contact.status) == (
        "presa@lidl.ro",
        "generic",
        "unverified",
    )
    assert contact.handles == ["lidlromania"]
    assert contact.found_at == date(2026, 12, 12)


def test_linkedin_source_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    urls = [
        "https://linkedin.com/in/x",
        "https://www.linkedin.com/in/x",
        "https://ro.linkedin.com/in/x",
    ]
    for i, url in enumerate(urls):
        warnings = load(conn, org, row(sourceUrl=url, value=f"x{i}@lidl.ro"))
        assert len(warnings) == 1 and "LinkedIn" in warnings[0]
    assert best_contact(conn, org.id, "Lidl") is None


def test_non_http_source_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    assert len(load(conn, org, row(sourceUrl="file:///c:/x.html"))) == 1
    assert best_contact(conn, org.id, "Lidl") is None


def test_missing_fields_are_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    bad: dict[str, JsonValue] = {k: v for k, v in row().items() if k != "value"}
    warnings = load(conn, org, bad, row(kind="boss"), "not an object")  # type: ignore[arg-type]
    assert len(warnings) == 3
    assert best_contact(conn, org.id, "Lidl") is None


def test_reimport_keeps_status(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row())
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    set_status(conn, org.id, contact.id, "opted_out")
    load(conn, org, row(foundAt="2026-12-20"))
    stored = conn.execute("SELECT status, found_at FROM brand_contacts").fetchone()
    assert tuple(stored) == ("opted_out", "2026-12-20")


def test_contact_matches_by_handle(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row())
    contact = best_contact(conn, org.id, "lidlromania")
    assert contact is not None and contact.brand == "Lidl"
    assert best_contact(conn, org.id, "@LidlRomania") is not None


def test_contact_matches_folded_name(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row(brand="LIDL"))
    assert best_contact(conn, org.id, "Lidl") is not None


def test_contact_matches_catalog_name_variant(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Banca Transilvania", category="banking", name_variants=["BT"]),
    )
    load(conn, org, row(brand="Banca Transilvania", handles=[], value="presa@bancatransilvania.ro"))
    assert best_contact(conn, org.id, "BT") is not None


def test_best_contact_reads_the_catalog_once(conn: sqlite3.Connection, org: Organization) -> None:
    # #178: the catalog was re-read for every contact row, so the Radar feed took ~50 s.
    add_sponsor(conn, org.id, SponsorCreate(brand="Lidl", category="grocery_retail"))
    load(conn, org, *(row(brand=f"Brand {i}", value=f"x{i}@b.ro") for i in range(30)), row())
    reads: list[str] = []
    conn.set_trace_callback(lambda sql: reads.append(sql) if "sponsor_catalog" in sql else None)
    try:
        contact = best_contact(conn, org.id, "Lidl")
    finally:
        conn.set_trace_callback(None)
    assert contact is not None and contact.value == "presa@lidl.ro"
    assert len(reads) <= 1


def test_verified_beats_unverified_and_generic_beats_person(
    conn: sqlite3.Connection, org: Organization
) -> None:
    load(
        conn,
        org,
        row(value="ana@lidl.ro", kind="person"),
        row(value="presa@lidl.ro", kind="generic"),
        row(value="agency@ag.ro", kind="agency"),
    )
    first = best_contact(conn, org.id, "Lidl")
    assert first is not None and first.value == "presa@lidl.ro"
    person = conn.execute("SELECT id FROM brand_contacts WHERE value = 'ana@lidl.ro'").fetchone()
    set_status(conn, org.id, person["id"], "verified")
    best = best_contact(conn, org.id, "Lidl")
    assert best is not None and best.value == "ana@lidl.ro"


def test_opted_out_and_bounced_are_never_best(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row(value="a@lidl.ro"), row(value="b@lidl.ro"))
    for r in conn.execute("SELECT id, value FROM brand_contacts").fetchall():
        set_status(conn, org.id, r["id"], "opted_out" if r["value"] == "a@lidl.ro" else "bounced")
    assert best_contact(conn, org.id, "Lidl") is None


def test_contacts_are_scoped_to_the_org(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row())
    other = create_org(conn, "Other Org")
    assert best_contact(conn, other.id, "Lidl") is None
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    assert set_status(conn, other.id, contact.id, "verified") is None


def test_import_file(conn: sqlite3.Connection, org: Organization) -> None:
    warnings: list[str] = []
    assert import_contacts_file(conn, org.id, warnings) == 0
    path = contacts_file()
    assert path == data_dir() / "imports" / "chrome" / "contacts" / "brands.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([row()]), encoding="utf-8")
    assert import_contacts_file(conn, org.id, warnings) == 1
    assert warnings == []


def test_contact_channel_from_value() -> None:
    assert contact_channel("presa@lidl.ro") == "email"
    assert contact_channel("https://www.persil.ro/contact.html") == "form"
    assert contact_channel("http://x.ro/contact") == "form"
    assert contact_channel("+4021.211.14.15") == "phone"
    assert contact_channel("031 630.53.33") == "phone"


def test_import_stores_the_channel(conn: sqlite3.Connection, org: Organization) -> None:
    load(conn, org, row(), row(value="https://www.lidl.ro/contact"), row(value="031 630.53.33"))
    stored = dict(conn.execute("SELECT value, channel FROM brand_contacts").fetchall())
    assert stored == {
        "presa@lidl.ro": "email",
        "https://www.lidl.ro/contact": "form",
        "031 630.53.33": "phone",
    }
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None and contact.channel == "email"


def test_create_tables_backfills_the_channel(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "old_contacts.db")
    old.row_factory = sqlite3.Row
    old.execute(
        "CREATE TABLE brand_contacts (id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL,"
        " brand TEXT NOT NULL, handles_json TEXT NOT NULL DEFAULT '[]', value TEXT NOT NULL,"
        " kind TEXT NOT NULL, source_url TEXT NOT NULL, found_at TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'unverified', UNIQUE (org_id, brand, value))"
    )
    for value in ("presa@lidl.ro", "https://www.persil.ro/contact.html", "+4021.211.14.15"):
        old.execute(
            "INSERT INTO brand_contacts (org_id, brand, value, kind, source_url, found_at)"
            " VALUES (1, 'Lidl', ?, 'generic', 'https://lidl.ro', '2026-12-12')",
            (value,),
        )
    old.commit()
    create_tables(old)
    stored = dict(old.execute("SELECT value, channel FROM brand_contacts").fetchall())
    assert stored == {
        "presa@lidl.ro": "email",
        "https://www.persil.ro/contact.html": "form",
        "+4021.211.14.15": "phone",
    }
    old.close()


def test_email_beats_form_and_phone_but_verified_beats_all(
    conn: sqlite3.Connection, org: Organization
) -> None:
    load(
        conn,
        org,
        row(value="031 630.53.33", foundAt="2026-12-13"),
        row(value="https://www.lidl.ro/contact", foundAt="2026-12-13"),
        row(value="presa@lidl.ro", foundAt="2026-12-01"),
    )
    first = best_contact(conn, org.id, "Lidl")
    assert first is not None and first.value == "presa@lidl.ro"
    phone = conn.execute("SELECT id FROM brand_contacts WHERE value = '031 630.53.33'").fetchone()
    set_status(conn, org.id, phone["id"], "verified")
    best = best_contact(conn, org.id, "Lidl")
    assert best is not None and best.value == "031 630.53.33" and best.channel == "phone"


def test_contact_channel_scheme_less_url_is_a_form() -> None:
    assert contact_channel("www.lidl.ro/contact") == "form"
    assert contact_channel("lidl.ro/contact") == "form"
    assert contact_channel("mailto:presa@lidl.ro") == "email"
    assert contact_channel("tel:+4021211") == "phone"


def test_import_normalises_values_and_never_writes_an_empty_channel(
    conn: sqlite3.Connection, org: Organization
) -> None:
    load(
        conn,
        org,
        row(value="www.lidl.ro/contact", channel="form"),
        row(value="lidl.ro/ajutor"),
        row(value="MAILTO:presa@lidl.ro", channel="phone"),
        row(value="tel:031 630.53.33"),
        row(value="https://www.lidl.ro/x", channel=""),
        row(value="presa2@lidl.ro", channel="carrier pigeon"),
    )
    stored = dict(conn.execute("SELECT value, channel FROM brand_contacts").fetchall())
    assert stored == {
        "https://www.lidl.ro/contact": "form",
        "https://lidl.ro/ajutor": "form",
        "presa@lidl.ro": "email",
        "031 630.53.33": "phone",
        "https://www.lidl.ro/x": "form",
        "presa2@lidl.ro": "email",
    }


def test_the_session_channel_is_used_when_it_fits_the_value() -> None:
    assert normalise_contact("presa@lidl.ro", "email") == ("presa@lidl.ro", "email")
    assert normalise_contact("presa@lidl.ro", "form") == ("presa@lidl.ro", "email")
    assert normalise_contact("lidl.ro/contact", "form") == ("https://lidl.ro/contact", "form")
    assert normalise_contact("lidl.ro/contact", None) == ("https://lidl.ro/contact", "form")


def test_a_row_with_an_empty_channel_never_breaks_best_contact(
    conn: sqlite3.Connection, org: Organization
) -> None:
    # A checkout without #160 imports into the shared DB: its INSERT leaves channel ''.
    load(conn, org, row(), row(value="https://www.lidl.ro/contact"))
    conn.execute("UPDATE brand_contacts SET channel = ''")
    conn.commit()
    contact = best_contact(conn, org.id, "Lidl")
    assert contact is not None
    assert (contact.value, contact.channel) == ("presa@lidl.ro", "email")
