"""Public business contacts for brands, from the Claude-in-Chrome export
`data/imports/chrome/contacts/brands.json` (#114). A contact stays `unverified` until a rep
changes it. A re-import updates where and when it was found, never its status, so an
opted-out contact stays out. LinkedIn is never a source."""

import json
import re
import sqlite3
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import get_args
from urllib.parse import urlparse

from app.config import data_dir
from app.models.schemas import (
    BrandContact,
    ContactChannel,
    ContactKind,
    ContactStatus,
    Sponsor,
)
from app.services.cache import JsonValue, as_list, as_str
from app.services.import_files import read_json
from app.services.orgs import brand_key, catalog_by_id, match_sponsor

_KINDS: tuple[str, ...] = get_args(ContactKind)
_KIND_ORDER = {"generic": 0, "agency": 1, "person": 2}
_CHANNEL_ORDER = {"email": 0, "form": 1, "phone": 2}
_HIDDEN: tuple[ContactStatus, ...] = ("opted_out", "bounced")


def contacts_file() -> Path:
    return data_dir() / "imports" / "chrome" / "contacts" / "brands.json"


_DOMAIN_PATH = re.compile(r"^[\w.-]+\.[a-z]{2,}(?:[/?#]|$)", re.IGNORECASE)


def contact_channel(value: str) -> ContactChannel:
    """The medium of a contact value: an address with `@` is an email, a URL or a bare
    domain path (`lidl.ro/contact`) is a contact form, anything else is a phone number."""
    text = value.strip()
    lowered = text.lower()
    if lowered.startswith("mailto:"):
        return "email"
    if lowered.startswith("tel:"):
        return "phone"
    if "@" in text and "://" not in text:
        return "email"
    if lowered.startswith(("http://", "https://")) or _DOMAIN_PATH.match(text):
        return "form"
    return "phone"


def normalise_contact(value: str, hint: str | None = None) -> tuple[str, ContactChannel]:
    """The value as it is stored and its channel: `mailto:` and `tel:` are stripped and a
    scheme-less URL gets `https://`. The Chrome session's own `hint` is used when it is a
    valid channel that fits the value; otherwise the channel is inferred from the value, so a
    stored form is always an http(s) URL and the channel is never empty."""
    text = value.strip()
    lowered = text.lower()
    if lowered.startswith("mailto:"):
        text = text[len("mailto:") :].strip()
    elif lowered.startswith("tel:"):
        text = text[len("tel:") :].strip()
    inferred = contact_channel(text)
    if inferred == "form" and not text.lower().startswith(("http://", "https://")):
        text = f"https://{text}"
    for channel in get_args(ContactChannel):
        if hint == channel and channel == inferred:
            return text, channel
    return text, inferred


def _row_channel(row: sqlite3.Row) -> ContactChannel:
    """The stored channel; a row an older checkout wrote without one is inferred."""
    stored: str | None = row["channel"]
    for channel in get_args(ContactChannel):
        if stored == channel:
            return channel
    return contact_channel(row["value"])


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
        value, channel = normalise_contact(as_str(item["value"]) or "", as_str(item.get("channel")))
        handles = sorted({_handle(h) for x in as_list(item.get("handles")) if (h := as_str(x))})
        conn.execute(
            "INSERT INTO brand_contacts (org_id, brand, handles_json, value, channel, kind,"
            " source_url, found_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (org_id, brand, value) DO UPDATE SET"
            " handles_json = excluded.handles_json, channel = excluded.channel,"
            " kind = excluded.kind,"
            " source_url = excluded.source_url, found_at = excluded.found_at",
            (
                org_id,
                (as_str(item["brand"]) or "").strip(),
                json.dumps([h for h in handles if h]),
                value,
                channel,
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
        channel=_row_channel(row),
        kind=row["kind"],
        source_url=row["source_url"],
        found_at=row["found_at"],
        status=row["status"],
    )


def brand_keys(catalog: Sequence[Sponsor], brand: str) -> set[str]:
    """The brand's own key and, when the catalog knows it, its catalog brand's key."""
    keys = {brand_key(brand)}
    sponsor = match_sponsor(catalog, brand)
    if sponsor is not None:
        keys.add(brand_key(sponsor.brand))
    return keys


def best_contact(conn: sqlite3.Connection, org_id: int, brand: str) -> BrandContact | None:
    """The brand's best usable contact: matched by name, catalog name variant or account
    handle; never opted out or bounced. Verified first; then email, form, phone; then
    generic, agency, person; then the newest find."""
    # The catalog is read once and each distinct contact brand matched once (#178): a lookup
    # per contact row made the Radar feed take ~50 s with a few hundred contacts.
    catalog = catalog_by_id(conn, org_id)
    wanted = brand_keys(catalog, brand)
    handle = _handle(brand)
    rows = conn.execute(
        "SELECT * FROM brand_contacts WHERE org_id = ? AND status NOT IN (?, ?)",
        (org_id, *_HIDDEN),
    ).fetchall()
    keys_of: dict[str, set[str]] = {}
    found: list[sqlite3.Row] = []
    for r in rows:
        name: str = r["brand"]
        if name not in keys_of:
            keys_of[name] = brand_keys(catalog, name)
        if keys_of[name] & wanted or handle in json.loads(r["handles_json"]):
            found.append(r)
    if not found:
        return None
    found.sort(key=lambda r: r["id"])
    found.sort(key=lambda r: r["found_at"], reverse=True)
    found.sort(
        key=lambda r: (
            r["status"] != "verified",
            _CHANNEL_ORDER[_row_channel(r)],
            _KIND_ORDER[r["kind"]],
        )
    )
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
    """Answers `best_contact(conn, org_id, brand) is not None` for many brands, reading the
    catalog and the contacts once. It matches exactly as `best_contact` does; the ranking
    does not matter for existence."""
    catalog = catalog_by_id(conn, org_id)
    keys_of: dict[str, set[str]] = {}
    contacts: list[tuple[set[str], list[str]]] = []
    for r in conn.execute(
        "SELECT brand, handles_json FROM brand_contacts WHERE org_id = ? AND status NOT IN (?, ?)",
        (org_id, *_HIDDEN),
    ):
        name: str = r["brand"]
        if name not in keys_of:
            keys_of[name] = brand_keys(catalog, name)
        contacts.append((keys_of[name], json.loads(r["handles_json"])))

    def has_contact(brand: str) -> bool:
        wanted = brand_keys(catalog, brand)
        handle = _handle(brand)
        return any(keys & wanted or handle in handles for keys, handles in contacts)

    return has_contact
