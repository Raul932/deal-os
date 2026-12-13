import json
import sqlite3
from datetime import date

from app.config import data_dir
from app.models.schemas import Organization, SponsorCreate
from app.services.brand_contacts import (
    best_contact,
    contacts_file,
    import_contacts,
    import_contacts_file,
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
