"""Sponsor catalog suggestions a rep approves or dismisses on Setup (#162). They come from the
Claude-in-Chrome research file `data/imports/chrome/contacts/competitors_suggested.json`, and
from the model for a Radar campaign brand that nothing covers yet. A suggestion's name
variants hold the brand's account handles (from `brand_contacts`), so an approved brand
matches the posts that only tag its handle. A re-import never changes a status: a dismissed
suggestion stays dismissed."""

import json
import re
import sqlite3
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from app.config import data_dir, load_categories
from app.models.schemas import CatalogSuggestion, Sponsor, SponsorCreate, SuggestionApproval
from app.services.cache import CacheMissError, JsonValue, as_list, as_str
from app.services.import_files import read_json
from app.services.llm import LlmError, ModelClient
from app.services.orgs import (
    SponsorExistsError,
    add_sponsor,
    brand_key,
    check_categories,
    fold,
    list_sponsors,
    match_sponsor,
    sponsor_clash,
    suggest_sponsor,
)

HANDLE = re.compile(r"[a-z0-9._]+")


class SuggestionNotFoundError(LookupError):
    """No pending suggestion with this id in the organization."""


class MissingCategoryError(ValueError):
    """The suggestion has no category and the approval gives none."""


def suggestions_file() -> Path:
    return data_dir() / "imports" / "chrome" / "contacts" / "competitors_suggested.json"


def _dedupe(names: Sequence[str], *, drop: str | None = None) -> list[str]:
    """Names in order, trimmed, the first of each `fold` kept, blanks and `drop` removed."""
    seen = {fold(drop)} if drop is not None else set[str]()
    kept: list[str] = []
    for name in names:
        key = fold(name)
        if key and key not in seen:
            seen.add(key)
            kept.append(name.strip())
    return kept


def _handles(conn: sqlite3.Connection, org_id: int, brand: str) -> list[str]:
    """The account handles `brand_contacts` holds for the brand (same `brand_key`)."""
    key = brand_key(brand)
    found: list[str] = []
    for row in conn.execute(
        "SELECT brand, handles_json FROM brand_contacts WHERE org_id = ? ORDER BY id", (org_id,)
    ):
        if brand_key(row["brand"]) == key:
            found.extend(json.loads(row["handles_json"]))
    return found


def _date(text: str | None) -> str | None:
    try:
        return date.fromisoformat((text or "")[:10]).isoformat()
    except ValueError:
        return None


INSERT_SQL = """
INSERT INTO catalog_suggestions (org_id, brand, category, competitors_json, name_variants_json,
    reason, source, suggested_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""
UPSERT_SQL = (
    INSERT_SQL
    + """ON CONFLICT (org_id, brand) DO UPDATE SET category = excluded.category,
    competitors_json = excluded.competitors_json, name_variants_json = excluded.name_variants_json,
    reason = excluded.reason, source = excluded.source, suggested_at = excluded.suggested_at
WHERE catalog_suggestions.status = 'pending'
"""
)


def import_suggestions(
    conn: sqlite3.Connection, org_id: int, items: Sequence[JsonValue], warnings: list[str]
) -> int:
    """Upserts each valid row on (org, brand) and returns how many were read. A row without a
    brand or a competitor is skipped with a reason in `warnings`. A category outside the shared
    list is stored as `None`. Only a pending suggestion is updated."""
    known = load_categories()
    written = 0
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            warnings.append(f"suggestion {index}: not an object, skipped")
            continue
        brand = (as_str(item.get("brand")) or "").strip()
        if not brand:
            warnings.append(f"suggestion {index}: missing brand, skipped")
            continue
        competitors = _dedupe(
            [c for x in as_list(item.get("competitors")) if (c := as_str(x))], drop=brand
        )
        if not competitors:
            warnings.append(f"suggestion {index} ({brand!r}): no competitors, skipped")
            continue
        category = as_str(item.get("category"))
        conn.execute(
            UPSERT_SQL,
            (
                org_id,
                brand,
                category if category in known else None,
                json.dumps(competitors, ensure_ascii=False),
                json.dumps(_dedupe([brand, *_handles(conn, org_id, brand)]), ensure_ascii=False),
                (as_str(item.get("reason")) or "").strip() or None,
                "chrome",
                _date(as_str(item.get("suggestedAt"))),
            ),
        )
        written += 1
    conn.commit()
    return written


def import_suggestions_file(conn: sqlite3.Connection, org_id: int, warnings: list[str]) -> int:
    """Imports `suggestions_file()` for the org; 0 without a file."""
    path = suggestions_file()
    if not path.is_file():
        return 0
    return import_suggestions(conn, org_id, as_list(read_json(path, warnings)), warnings)


def _covers(brand: str, variants: Sequence[str], name: str) -> bool:
    """Whether a campaign brand `name` (often a handle) is this suggestion's brand: the same
    as the brand or a name variant under `fold`, or under `brand_key` (larocheposay =
    La Roche-Posay)."""
    names = [brand, *variants]
    if fold(name) in {fold(n) for n in names}:
        return True
    key = brand_key(name)
    return bool(key) and key in {brand_key(n) for n in names}


def _suggestion(row: sqlite3.Row, campaign_brand: str | None) -> CatalogSuggestion:
    return CatalogSuggestion(
        id=row["id"],
        brand=row["brand"],
        category=row["category"],
        competitors=json.loads(row["competitors_json"]),
        name_variants=json.loads(row["name_variants_json"]),
        reason=row["reason"],
        source=row["source"],
        suggested_at=row["suggested_at"],
        campaign_brand=campaign_brand,
    )


def list_suggestions(conn: sqlite3.Connection, org_id: int) -> list[CatalogSuggestion]:
    """The org's pending suggestions whose brand the catalog does not know yet. The ones that
    name a current Radar campaign brand come first, then by brand."""
    sponsors = list_sponsors(conn, org_id)
    campaigns = [
        r["brand"]
        for r in conn.execute(
            "SELECT DISTINCT brand FROM campaigns WHERE org_id = ? AND is_current = 1"
            " ORDER BY brand",
            (org_id,),
        )
        if match_sponsor(sponsors, r["brand"]) is None
    ]
    found: list[CatalogSuggestion] = []
    for row in conn.execute(
        "SELECT * FROM catalog_suggestions WHERE org_id = ? AND status = 'pending'", (org_id,)
    ):
        if match_sponsor(sponsors, row["brand"]) is not None:
            continue
        variants: list[str] = json.loads(row["name_variants_json"])
        linked = next((c for c in campaigns if _covers(row["brand"], variants, c)), None)
        found.append(_suggestion(row, linked))
    found.sort(key=lambda s: (s.campaign_brand is None, s.brand.casefold(), s.id))
    return found


def approve_suggestion(
    conn: sqlite3.Connection, org_id: int, suggestion_id: int, body: SuggestionApproval
) -> Sponsor:
    """Adds the suggestion to the catalog with its competitors and name variants, under the
    rep's brand and category when given, and marks it approved. Variants another catalog entry
    already claims are left out. Raises `SuggestionNotFoundError`, `MissingCategoryError`,
    `UnknownCategoryError` and `SponsorExistsError` (the brand is in the catalog). The caller
    re-detects the ledger."""
    row = conn.execute(
        "SELECT * FROM catalog_suggestions WHERE id = ? AND org_id = ? AND status = 'pending'",
        (suggestion_id, org_id),
    ).fetchone()
    if row is None:
        raise SuggestionNotFoundError(suggestion_id)
    brand = (body.brand or "").strip() or row["brand"]
    category = body.category or row["category"]
    if category is None:
        raise MissingCategoryError(row["brand"])
    check_categories(category, None)
    if sponsor_clash(conn, org_id, [brand]) is not None:
        raise SponsorExistsError(brand)
    variants = [
        n
        for n in _dedupe([brand, row["brand"], *json.loads(row["name_variants_json"])])
        if sponsor_clash(conn, org_id, [n]) is None
    ]
    sponsor, _ = add_sponsor(
        conn,
        org_id,
        SponsorCreate(
            brand=brand,
            category=category,
            competitors=_dedupe(json.loads(row["competitors_json"]), drop=brand),
            name_variants=variants,
            notes=row["reason"],
        ),
    )
    conn.execute("UPDATE catalog_suggestions SET status = 'approved' WHERE id = ?", (row["id"],))
    conn.commit()
    return sponsor


def dismiss_suggestion(conn: sqlite3.Connection, org_id: int, suggestion_id: int) -> bool:
    """False when no pending suggestion has this id in the org."""
    cur = conn.execute(
        "UPDATE catalog_suggestions SET status = 'dismissed'"
        " WHERE id = ? AND org_id = ? AND status = 'pending'",
        (suggestion_id, org_id),
    )
    conn.commit()
    return cur.rowcount > 0


def display_brand(handle: str, variants: Sequence[str]) -> str:
    """The first name variant that does not look like an account handle, else `handle`."""
    return next(
        (v.strip() for v in variants if v.strip() and not HANDLE.fullmatch(v.strip())), handle
    )


def suggest_for_brands(
    conn: sqlite3.Connection,
    org_id: int,
    brands: Sequence[str],
    client: ModelClient,
    today: date,
) -> tuple[int, int]:
    """Asks the model (`orgs.suggest_sponsor`, validated and cached) for each brand that is not
    in the catalog and that no suggestion in any status covers. Returns (made, failed): a model
    error skips the brand."""
    sponsors = list_sponsors(conn, org_id)
    made = failed = 0
    for name in dict.fromkeys(b.strip() for b in brands if b.strip()):
        if match_sponsor(sponsors, name) is not None:
            continue
        rows = conn.execute(
            "SELECT brand, name_variants_json FROM catalog_suggestions WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        if any(_covers(r["brand"], json.loads(r["name_variants_json"]), name) for r in rows):
            continue
        try:
            answer = suggest_sponsor(name, client=client)
        except (LlmError, CacheMissError):
            failed += 1
            continue
        brand = display_brand(name, answer.name_variants)
        cur = conn.execute(
            INSERT_SQL + "ON CONFLICT (org_id, brand) DO NOTHING",
            (
                org_id,
                brand,
                answer.category,
                json.dumps(_dedupe(answer.competitors, drop=brand), ensure_ascii=False),
                json.dumps(_dedupe([brand, name, *answer.name_variants]), ensure_ascii=False),
                None,
                "model",
                today.isoformat(),
            ),
        )
        made += cur.rowcount
    conn.commit()
    return made, failed
