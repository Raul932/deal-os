"""Public business contacts for brands, from the Claude-in-Chrome export
`data/imports/chrome/contacts/brands.json` (#114). A contact stays `unverified` until a rep
changes it. A re-import updates where and when it was found, never its status, so an
opted-out contact stays out. LinkedIn is never a source."""

import json
import sqlite3
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import get_args
from urllib.parse import urlparse

from app.config import data_dir
from app.models.schemas import BrandContact, ContactKind, ContactStatus
from app.services.cache import JsonValue, as_list, as_str
from app.services.import_files import read_json
from app.services.orgs import brand_key, find_sponsor, list_sponsors, match_sponsor

_KINDS: tuple[str, ...] = get_args(ContactKind)
_KIND_ORDER = {"generic": 0, "agency": 1, "person": 2}
_HIDDEN: tuple[ContactStatus, ...] = ("opted_out", "bounced")


def contacts_file() -> Path:
    return data_dir() / "imports" / "chrome" / "contacts" / "brands.json"


def _handle(text: str) -> str:
    return text.strip().lstrip("@").lower()


def _reject(item: dict[str, JsonValue]) -> str | None:
    """Why a row cannot be stored, or `None` when it can."""
    for name in ("brand", "value", "kind", "sourceUrl", "foundAt"):
        if not (as_str(item.get(name)) or "").strip():
            return f"missing {name}"
    if item.get("kind") not in _KINDS:
        return f"unknown kind {item.get('kind')!r}"
    url = urlparse(as_str(item.get("sourceUrl")) or "")
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or not host:
        return "source is not an http(s) page"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "LinkedIn is never a contact source"
    try:
        date.fromisoformat((as_str(item.get("foundAt")) or "")[:10])
    except ValueError:
        return "foundAt is not a date"
    return None


def import_contacts(
    conn: sqlite3.Connection, org_id: int, items: list[JsonValue], warnings: list[str]
) -> int:
    """Upserts each valid row on (org, brand, value) and returns how many were written. A bad
    row is skipped with a reason in `warnings`. The status of a stored contact never changes."""
    written = 0
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            warnings.append(f"contact {index}: not an object, skipped")
            continue
        reason = _reject(item)
        if reason is not None:
            warnings.append(f"contact {index} ({item.get('brand')!r}): {reason}, skipped")
            continue
        handles = sorted({_handle(h) for x in as_list(item.get("handles")) if (h := as_str(x))})
        conn.execute(
            "INSERT INTO brand_contacts (org_id, brand, handles_json, value, kind, source_url,"
            " found_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (org_id, brand, value) DO UPDATE SET"
            " handles_json = excluded.handles_json, kind = excluded.kind,"
            " source_url = excluded.source_url, found_at = excluded.found_at",
            (
                org_id,
                (as_str(item["brand"]) or "").strip(),
                json.dumps([h for h in handles if h]),
                (as_str(item["value"]) or "").strip(),
                item["kind"],
                as_str(item["sourceUrl"]),
                (as_str(item["foundAt"]) or "")[:10],
            ),
        )
        written += 1
    conn.commit()
    return written


def import_contacts_file(conn: sqlite3.Connection, org_id: int, warnings: list[str]) -> int:
    """Imports `contacts_file()` for the org; 0 without a file."""
    path = contacts_file()
    if not path.is_file():
        return 0
    return import_contacts(conn, org_id, as_list(read_json(path, warnings)), warnings)


def _contact(row: sqlite3.Row) -> BrandContact:
    return BrandContact(
        id=row["id"],
        brand=row["brand"],
        handles=json.loads(row["handles_json"]),
        value=row["value"],
        kind=row["kind"],
        source_url=row["source_url"],
        found_at=row["found_at"],
        status=row["status"],
    )


def _keys(conn: sqlite3.Connection, org_id: int, brand: str) -> set[str]:
    """The brand's own key and, when the catalog knows it, its catalog brand's key."""
    keys = {brand_key(brand)}
    sponsor = find_sponsor(conn, org_id, brand)
    if sponsor is not None:
        keys.add(brand_key(sponsor.brand))
    return keys


def best_contact(conn: sqlite3.Connection, org_id: int, brand: str) -> BrandContact | None:
    """The brand's best usable contact: matched by name, catalog name variant or account
    handle; never opted out or bounced. Verified first, then generic, agency, person, then the
    newest find."""
    wanted = _keys(conn, org_id, brand)
    handle = _handle(brand)
    rows = conn.execute(
        "SELECT * FROM brand_contacts WHERE org_id = ? AND status NOT IN (?, ?)",
        (org_id, *_HIDDEN),
    ).fetchall()
    found = [
        r
        for r in rows
        if _keys(conn, org_id, r["brand"]) & wanted or handle in json.loads(r["handles_json"])
    ]
    if not found:
        return None
    found.sort(key=lambda r: r["id"])
    found.sort(key=lambda r: r["found_at"], reverse=True)
    found.sort(key=lambda r: (r["status"] != "verified", _KIND_ORDER[r["kind"]]))
    return _contact(found[0])


def set_status(
    conn: sqlite3.Connection, org_id: int, contact_id: int, status: ContactStatus
) -> BrandContact | None:
    """Sets the org's contact status; `None` when the contact is not the org's."""
    conn.execute(
        "UPDATE brand_contacts SET status = ? WHERE id = ? AND org_id = ?",
        (status, contact_id, org_id),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM brand_contacts WHERE id = ? AND org_id = ?", (contact_id, org_id)
    ).fetchone()
    return _contact(row) if row else None


def contact_checker(conn: sqlite3.Connection, org_id: int) -> Callable[[str], bool]:
    """Answers `best_contact(conn, org_id, brand) is not None` for many brands: reads the
    catalog and the contacts once, where `best_contact` reads the catalog once per contact."""
    sponsors = sorted(list_sponsors(conn, org_id), key=lambda s: s.id)  # as `find_sponsor`

    def keys(brand: str) -> set[str]:
        found = {brand_key(brand)}
        sponsor = match_sponsor(sponsors, brand)
        if sponsor is not None:
            found.add(brand_key(sponsor.brand))
        return found

    rows = conn.execute(
        "SELECT brand, handles_json FROM brand_contacts WHERE org_id = ? AND status NOT IN (?, ?)",
        (org_id, *_HIDDEN),
    ).fetchall()
    contacts = [(keys(r["brand"]), set(json.loads(r["handles_json"]))) for r in rows]

    def has_contact(brand: str) -> bool:
        wanted = keys(brand)
        handle = _handle(brand)
        return any(k & wanted or handle in handles for k, handles in contacts)

    return has_contact
