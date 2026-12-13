"""Sponsor catalog suggestions a rep approves or dismisses on Setup (#162). They come from the
Claude-in-Chrome research file of the organization
(`data/imports/chrome/contacts/<org_id>/competitors_suggested.json`), and
from the model for a Radar campaign brand that nothing covers yet. A suggestion's name
variants hold the brand's account handles (from `brand_contacts`), so an approved brand
matches the posts that only tag its handle. A re-import never changes a status: a dismissed
suggestion stays dismissed."""

import json
import logging
import re
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from app.config import data_dir, load_categories, load_pricing
from app.models.db import connect
from app.models.schemas import CatalogSuggestion, Sponsor, SponsorCreate, SuggestionApproval
from app.services.cache import CacheMissError, JsonValue, as_list, as_str
from app.services.import_files import read_json
from app.services.ledger import redetect_org
from app.services.llm import LlmError, ModelClient
from app.services.orgs import (
    SponsorExistsError,
    add_sponsor,
    brand_key,
    catalog_by_id,
    check_categories,
    find_sponsor,
    fold,
    get_org,
    get_sponsor,
    list_sponsors,
    match_sponsor,
    slugify,
    sponsor_clash,
    suggest_sponsor,
)

log = logging.getLogger(__name__)
HANDLE = re.compile(r"[a-z0-9._]+")


class SuggestionNotFoundError(LookupError):
    """No pending suggestion with this id in the organization."""


class MissingCategoryError(ValueError):
    """The suggestion has no category and the approval gives none."""


# The one organization the old, unscoped file `contacts/competitors_suggested.json` belongs to: the
# demo organization, as for `scripts.import_contacts`'s default (#114). Every other org reads
# only its own folder.
DEMO_ORG_SLUG = slugify("Global Records Group")
FILE_NAME = "competitors_suggested.json"


def suggestions_file(org_id: int, *, legacy: bool = False) -> Path:
    """The org's Chrome research file, in its own folder like the other import folders (#174).
    `legacy` is the old shared path."""
    base = data_dir() / "imports" / "chrome" / "contacts"
    return base / FILE_NAME if legacy else base / str(org_id) / FILE_NAME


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
    """Imports the org's `suggestions_file`; 0 without a file. Only the demo organization also
    reads the old shared file, and only when it has no folder of its own."""
    path = suggestions_file(org_id)
    if not path.is_file():
        org = get_org(conn, org_id)
        legacy = suggestions_file(org_id, legacy=True)
        if org is None or org.slug != DEMO_ORG_SLUG or not legacy.is_file():
            return 0
        path = legacy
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
    """The org's pending suggestions whose brand is not a roster sponsor yet (a hidden market
    brand can still be promoted, #187). The ones that name a current Radar campaign brand come
    first, then by brand."""
    sponsors = list_sponsors(conn, org_id, roster_only=True)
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


def _same_brand(found: Sponsor, name: str) -> bool:
    """Whether `name` is the catalog entry's brand or a name variant under `brand_key`: the
    entry `find_sponsor` returns can also be a longer-name prefix match, which is no clash."""
    key = brand_key(name)
    return bool(key) and key in {brand_key(n) for n in (found.brand, *found.name_variants)}


def approve_suggestion(
    conn: sqlite3.Connection, org_id: int, suggestion_id: int, body: SuggestionApproval
) -> Sponsor:
    """Adds the suggestion to the roster with its competitors and name variants, under the rep's
    brand and category when given, and marks it approved. A brand the catalog holds only as a
    hidden market brand (#187) is promoted: it keeps its name and settings, gains the
    suggestion's competitors and variants, and the rep's category. Variants another catalog
    entry already claims are left out. Raises `SuggestionNotFoundError`, `MissingCategoryError`,
    `UnknownCategoryError` and `SponsorExistsError` (the brand is a roster sponsor already).
    The caller re-detects the ledger."""
    row = conn.execute(
        "SELECT * FROM catalog_suggestions WHERE id = ? AND org_id = ? AND status = 'pending'",
        (suggestion_id, org_id),
    ).fetchone()
    if row is None:
        raise SuggestionNotFoundError(suggestion_id)
    brand = (body.brand or "").strip() or row["brand"]
    found = find_sponsor(conn, org_id, brand)
    if found is not None and not _same_brand(found, brand):
        found = None
    if found is not None:
        full = get_sponsor(conn, org_id, found.id)
        if full is not None and full.is_roster_sponsor:
            raise SponsorExistsError(brand)
    category = body.category or (found.category if found else row["category"])
    if category is None:
        raise MissingCategoryError(row["brand"])
    check_categories(category, None)
    other = found.id if found else None
    competitors = [*(found.competitors if found else []), *json.loads(row["competitors_json"])]
    names = [
        *(found.name_variants if found else []),
        brand,
        row["brand"],
        *json.loads(row["name_variants_json"]),
    ]
    own = found.brand if found else brand
    variants = [
        n
        for n in _dedupe([own, *names])
        if sponsor_clash(conn, org_id, [n], exclude_id=other) is None
    ]
    base = (
        found.model_dump(exclude={"id", "is_roster_sponsor", "roster_paid_posts"}) if found else {}
    )
    sponsor, _ = add_sponsor(
        conn,
        org_id,
        SponsorCreate.model_validate(
            {
                **base,
                "brand": own,
                "category": category,
                "competitors": _dedupe(competitors, drop=own),
                "name_variants": variants,
                "notes": (found.notes if found else None) or row["reason"],
            }
        ),
        by_user=True,
    )
    conn.execute("UPDATE catalog_suggestions SET status = 'approved' WHERE id = ?", (row["id"],))
    conn.commit()
    return sponsor


def recheck_posts(org_id: int) -> None:
    """Reruns Layer 1 over the org's stored posts, on a connection of its own: it takes minutes
    on real data, so the approval answers first and runs it as a background task. An error is
    logged, never raised: the approval is already saved."""
    try:
        with closing(connect()) as conn:
            redetect_org(conn, org_id)
    except Exception:
        log.exception("re-checking posts after a catalog approval failed (org %s)", org_id)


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


# A failed row keeps the time of the failed call in `suggested_at`; `list_suggestions` shows
# only pending rows.
class SuggestRun(NamedTuple):
    made: int
    failed: int
    capped: int  # brands left for a later scan: over the cap on model calls


def _failed_recently(row: sqlite3.Row, now: datetime, hours: int) -> bool:
    try:
        failed_at = datetime.fromisoformat(row["suggested_at"])
    except (TypeError, ValueError):
        return False
    if failed_at.tzinfo is None:
        failed_at = failed_at.replace(tzinfo=UTC)
    return now - failed_at < timedelta(hours=hours)


def suggest_for_brands(
    conn: sqlite3.Connection,
    org_id: int,
    brands: Sequence[str],
    client: ModelClient,
    today: date,
    *,
    now: datetime | None = None,
) -> SuggestRun:
    """Asks the model (`orgs.suggest_sponsor`, validated and cached) for each brand that no
    catalog row and no suggestion in any status covers (a hidden market brand already has its
    competitor cards). At most `max_model_calls_per_scan` brands are asked per run; the rest
    wait for the next scan. A brand whose call fails is kept as a `failed` row stamped with the
    time and is not asked again for `retry_failed_hours`. A model error never raises."""
    cfg = load_pricing().catalog_suggestions
    now = now or datetime.now(UTC)
    catalog = catalog_by_id(conn, org_id)
    made = failed = capped = calls = 0
    for name in dict.fromkeys(b.strip() for b in brands if b.strip()):
        if match_sponsor(catalog, name) is not None:
            continue
        rows = conn.execute(
            "SELECT id, brand, name_variants_json, status, suggested_at FROM catalog_suggestions"
            " WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        covering = [
            r for r in rows if _covers(r["brand"], json.loads(r["name_variants_json"]), name)
        ]
        hours = cfg.retry_failed_hours
        if any(r["status"] != "failed" or _failed_recently(r, now, hours) for r in covering):
            continue
        if calls >= cfg.max_model_calls_per_scan:
            capped += 1
            continue
        calls += 1
        try:
            answer = suggest_sponsor(name, client=client)
        except (LlmError, CacheMissError):
            failed += 1
            stamp = now.isoformat()
            if covering:
                conn.execute(
                    "UPDATE catalog_suggestions SET suggested_at = ? WHERE id = ?",
                    (stamp, covering[0]["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO catalog_suggestions (org_id, brand, name_variants_json, source,"
                    " suggested_at, status) VALUES (?, ?, ?, 'model', ?, 'failed')"
                    " ON CONFLICT (org_id, brand) DO NOTHING",
                    (org_id, name, json.dumps([name]), stamp),
                )
            continue
        for r in covering:  # the failed rows this answer replaces
            conn.execute("DELETE FROM catalog_suggestions WHERE id = ?", (r["id"],))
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
    return SuggestRun(made, failed, capped)
