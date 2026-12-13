"""Organizations and their setup data. The only code that writes organizations, entities,
sponsors and creators: the API and `scripts/seed_org.py` both go through it."""

import csv
import io
import json
import re
import sqlite3
import unicodedata
from collections.abc import Sequence
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Literal, Self

from pydantic import ValidationError, field_validator, model_validator

from app.config import load_categories
from app.models.schemas import (
    CompetitorExpansion,
    CreatorCreate,
    CreatorSummary,
    Entity,
    EntityCreate,
    ImportCounts,
    Organization,
    SetupStatus,
    Sponsor,
    SponsorCreate,
    SponsorUpdate,
)
from app.services.creators import creator_summary
from app.services.llm import ModelClient, call_llm
from app.services.youtube import YouTubeClient

TRUE_WORDS = {"true", "yes", "1"}
FALSE_WORDS = {"false", "no", "0"}
CREATOR_COLUMNS = (
    "name",
    "agency",
    "is_roster",
    "youtube_channel_id",
    "youtube_handle",
    "tiktok_handle",
    "instagram_handle",
    "notes",
)
SPONSOR_COLUMNS = (
    "brand",
    "category",
    "competitors",
    "adjacent_categories",
    "cooldown_days",
    "budget_tier",
    "age_restriction",
    "is_ecosystem_partner",
    "notes",
)


class OrgExistsError(ValueError):
    """An organization with the same slug already exists."""


class InvalidOrgNameError(ValueError):
    """The name has no ASCII letters or digits, so it makes an empty slug."""


class InvalidEntityNameError(ValueError):
    pass


class EntityNotFoundError(ValueError):
    """The entity does not exist in this organization."""


class EntityInUseError(ValueError):
    """Creators or productions still reference the entity."""

    def __init__(self, name: str, creators: int, productions: int) -> None:
        super().__init__(name, creators, productions)
        self.name = name
        self.creators = creators
        self.productions = productions


class SponsorExistsError(ValueError):
    """Another catalog brand has the same name, ignoring case and diacritics."""


class UnknownCategoryError(ValueError):
    """A category that is not on the shared list. `args[0]` is the category."""


class CreatorExistsError(ValueError):
    """A creator with the same name, ignoring case and diacritics. `args[0]` is its name."""


class NoHandleError(ValueError):
    """The creator has neither a YouTube nor a TikTok handle."""


class HandleNotFoundError(ValueError):
    """No YouTube channel has the handle. `args[0]` is the handle, as `@handle`."""


class YouTubeKeyMissingError(RuntimeError):
    """A handle needs resolving but `YOUTUBE_API_KEY` is not set."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def slugify(name: str) -> str:
    """Lower case, accents stripped, every run of other characters turned into one `-`."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


# --- Organizations -----------------------------------------------------------------------


def _org(row: sqlite3.Row) -> Organization:
    return Organization(
        id=row["id"], name=row["name"], slug=row["slug"], created_at=row["created_at"]
    )


def create_org(conn: sqlite3.Connection, name: str) -> Organization:
    slug = slugify(name)
    if not slug:
        raise InvalidOrgNameError(name)
    if get_org_by_slug(conn, slug) is not None:
        raise OrgExistsError(slug)
    try:
        cur = conn.execute(
            "INSERT INTO organizations (name, slug, created_at) VALUES (?, ?, ?)",
            (name, slug, _now()),
        )
    except sqlite3.IntegrityError as error:
        raise OrgExistsError(slug) from error
    conn.commit()
    org = get_org(conn, _lastrowid(cur))
    assert org is not None
    return org


def get_org(conn: sqlite3.Connection, org_id: int) -> Organization | None:
    row = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    return _org(row) if row else None


def get_org_by_slug(conn: sqlite3.Connection, slug: str) -> Organization | None:
    row = conn.execute("SELECT * FROM organizations WHERE slug = ?", (slug,)).fetchone()
    return _org(row) if row else None


def list_orgs(conn: sqlite3.Connection) -> list[Organization]:
    return [_org(r) for r in conn.execute("SELECT * FROM organizations ORDER BY id")]


def _count(conn: sqlite3.Connection, sql: str, *params: object) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0])


def setup_status(conn: sqlite3.Connection, org_id: int) -> SetupStatus:
    """How far the org's setup is. The org must exist."""
    org = get_org(conn, org_id)
    assert org is not None
    return SetupStatus(
        organization=org,
        entities_count=_count(conn, "SELECT COUNT(*) FROM entities WHERE org_id = ?", org_id),
        creators_count=_count(conn, "SELECT COUNT(*) FROM creators WHERE org_id = ?", org_id),
        sponsors_count=_count(
            conn,
            f"SELECT COUNT(*) FROM sponsor_catalog s WHERE s.org_id = ? AND {ROSTER_SPONSOR}",
            org_id,
        ),
        creators_indexing=_count(
            conn,
            "SELECT COUNT(*) FROM creators WHERE org_id = ?"
            " AND index_status IN ('pending', 'indexing')",
            org_id,
        ),
    )


def _lastrowid(cur: sqlite3.Cursor) -> int:
    assert cur.lastrowid is not None
    return cur.lastrowid


# --- Entities ----------------------------------------------------------------------------


def add_entity(conn: sqlite3.Connection, org_id: int, data: EntityCreate) -> tuple[Entity, bool]:
    """Returns the entity and whether it was created. An existing name, matched under `fold`,
    is left unchanged. The name is stripped; a blank one raises `InvalidEntityNameError`."""
    name = data.name.strip()
    if not name:
        raise InvalidEntityNameError("Type a name")
    wanted = fold(name)
    for row in conn.execute("SELECT id, name, kind FROM entities WHERE org_id = ?", (org_id,)):
        if fold(row["name"]) == wanted:
            return Entity(id=row["id"], name=row["name"], kind=row["kind"]), False
    cur = conn.execute(
        "INSERT INTO entities (org_id, name, kind) VALUES (?, ?, ?)",
        (org_id, name, data.kind),
    )
    conn.commit()
    return Entity(id=_lastrowid(cur), name=name, kind=data.kind), True


def list_entities(conn: sqlite3.Connection, org_id: int) -> list[Entity]:
    rows = conn.execute(
        "SELECT id, name, kind FROM entities WHERE org_id = ? ORDER BY name COLLATE NOCASE, id",
        (org_id,),
    )
    return [Entity(id=r["id"], name=r["name"], kind=r["kind"]) for r in rows]


def delete_entity(conn: sqlite3.Connection, org_id: int, entity_id: int) -> bool:
    """False when the entity is not in the org. Raises `EntityInUseError` while creators or
    productions reference it: they are never detached silently."""
    row = conn.execute(
        "SELECT name FROM entities WHERE id = ? AND org_id = ?", (entity_id, org_id)
    ).fetchone()
    if row is None:
        return False
    creators = _count(conn, "SELECT COUNT(*) FROM creators WHERE entity_id = ?", entity_id)
    productions = _count(conn, "SELECT COUNT(*) FROM productions WHERE entity_id = ?", entity_id)
    if creators or productions:
        raise EntityInUseError(row["name"], creators, productions)
    conn.execute("DELETE FROM entities WHERE id = ?", (entity_id,))
    conn.commit()
    return True


# --- Sponsors ----------------------------------------------------------------------------


# A roster sponsor (#182): added by hand, or paid for by a roster creator of the org (a
# `paid_ad` ledger row under the catalog brand). Read on every query, so a new paid post
# promotes the brand and a creator leaving the roster takes its brands along.
_ROSTER_PAID_POSTS = (
    "(SELECT COUNT(*) FROM brand_exposures b JOIN creators c ON c.id = b.creator_id"
    " WHERE c.org_id = s.org_id AND c.is_roster = 1 AND b.exposure_type = 'paid_ad'"
    " AND b.brand = s.brand)"
)
SPONSOR_SELECT = f"SELECT s.*, {_ROSTER_PAID_POSTS} AS roster_paid_posts FROM sponsor_catalog s"
ROSTER_SPONSOR = f"(s.added_by_user = 1 OR {_ROSTER_PAID_POSTS} > 0)"


def _sponsor(row: sqlite3.Row) -> Sponsor:
    """A catalog row. Roster status needs `SPONSOR_SELECT`'s `roster_paid_posts`: a plain
    `SELECT *` row (the matching paths) leaves both roster fields None, "not computed"."""
    keys = row.keys()
    paid: int | None = None
    is_roster: bool | None = None
    if "roster_paid_posts" in keys:
        paid = int(row["roster_paid_posts"])
        is_roster = bool(row["added_by_user"]) or paid > 0
    return Sponsor(
        is_roster_sponsor=is_roster,
        roster_paid_posts=paid,
        id=row["id"],
        brand=row["brand"],
        category=row["category"],
        competitors=json.loads(row["competitors_json"]),
        adjacent_categories=json.loads(row["adjacent_categories_json"]),
        cooldown_days=row["cooldown_days"],
        budget_tier=row["budget_tier"],
        age_restriction=row["age_restriction"],
        is_ecosystem_partner=bool(row["is_ecosystem_partner"]),
        name_variants=json.loads(row["name_variants_json"]),
        notes=row["notes"],
    )


def fold(text: str) -> str:
    """Case- and diacritic-insensitive form of a name, for matching brands."""
    decomposed = unicodedata.normalize("NFKD", text.strip())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


# `fold` itself stays uncached: it also folds whole scripts and transcripts. Brand names are
# short and folded for every catalog name on every match (#178), so only they are cached.
@lru_cache(maxsize=4096)
def _fold_name(name: str) -> str:
    return fold(name)


@lru_cache(maxsize=8192)
def brand_key(name: str) -> str:
    """A brand name with case, diacritics, spaces and punctuation ignored: Coca Cola = Coca-Cola."""
    return re.sub(r"[\W_]+", "", _fold_name(name))


def match_sponsor(sponsors: Sequence[Sponsor], brand: str) -> Sponsor | None:
    """The sponsor in `sponsors` whose brand or a name variant matches `brand`: the same name
    ignoring case and diacritics, else the same under `brand_key` (Coca Cola = Coca-Cola),
    else the longest catalog name that opens `brand` at a word boundary ("Pepsi Max Zero"
    finds "Pepsi Max"). The first sponsor wins a clash."""
    wanted = _fold_name(brand)
    if not wanted:
        return None
    key = brand_key(brand)
    by_key: Sponsor | None = None
    best: tuple[int, Sponsor] | None = None
    for sponsor in sponsors:
        for name in (sponsor.brand, *sponsor.name_variants):
            folded = _fold_name(name)
            if folded == wanted:
                return sponsor
            if by_key is None and key and brand_key(name) == key:
                by_key = sponsor
            longer = best is None or len(folded) > best[0]
            if folded and wanted.startswith(folded + " ") and longer:
                best = (len(folded), sponsor)
    return by_key or (best[1] if best else None)


def catalog_by_id(conn: sqlite3.Connection, org_id: int) -> list[Sponsor]:
    """The org's catalog in id order: the order `match_sponsor` breaks clashes in. Read it once
    and pass it to `match_sponsor` when matching many names."""
    rows = conn.execute("SELECT * FROM sponsor_catalog WHERE org_id = ? ORDER BY id", (org_id,))
    return [_sponsor(row) for row in rows]


def find_sponsor(conn: sqlite3.Connection, org_id: int, brand: str) -> Sponsor | None:
    """The org's catalog entry that `match_sponsor` finds for `brand`."""
    return match_sponsor(catalog_by_id(conn, org_id), brand)


def catalog_categories(conn: sqlite3.Connection, org_id: int) -> list[str]:
    """The org's distinct sponsor categories, sorted."""
    rows = conn.execute(
        "SELECT DISTINCT category FROM sponsor_catalog WHERE org_id = ? ORDER BY category",
        (org_id,),
    )
    return [r["category"] for r in rows]


def check_categories(category: str | None, adjacent: list[str] | None) -> None:
    """Raises `UnknownCategoryError` for the first name that is not on the shared list."""
    known = load_categories()
    for name in [*([category] if category is not None else []), *(adjacent or [])]:
        if name not in known:
            raise UnknownCategoryError(name)


class SponsorSuggestion(CompetitorExpansion):
    """The LLM schema for a suggestion: the category must be on the shared list."""

    @field_validator("category")
    @classmethod
    def _listed_category(cls, value: str) -> str:
        if value not in load_categories():
            raise ValueError(f"category must be one of: {', '.join(load_categories())}")
        return value

    @field_validator("cooldown_days")
    @classmethod
    def _sane_cooldown(cls, value: int) -> int:
        if not 0 < value <= 365:
            raise ValueError("cooldown_days must be between 1 and 365")
        return value


def _dedupe(names: list[str], *, drop: str | None = None) -> list[str]:
    """Names in order, the first of each `fold` kept, blanks and `drop` removed."""
    seen = {fold(drop)} if drop is not None else set[str]()
    kept: list[str] = []
    for name in names:
        key = fold(name)
        if key and key not in seen:
            seen.add(key)
            kept.append(name.strip())
    return kept


def _suggestion_schema(brand: str) -> type[SponsorSuggestion]:
    """`SponsorSuggestion` that also needs a competitor other than `brand` itself, so an
    answer that is empty after the cleanup goes through `call_llm`'s retry."""

    class BrandSuggestion(SponsorSuggestion):
        @model_validator(mode="after")
        def _has_competitors(self) -> Self:
            if not _dedupe(self.competitors, drop=brand):
                raise ValueError(f"competitors must name at least one brand other than {brand}")
            return self

    return BrandSuggestion


def suggest_sponsor(brand: str, *, client: ModelClient | None = None) -> CompetitorExpansion:
    """The model's catalog entry for a brand: a category from the shared list, competitors,
    adjacent categories, a cooldown and name variants. Takes no organization, so the cached
    answer is shared. Raises `ValueError` for a blank brand, and the `LlmError`s (an answer
    with no competitor
    besides the brand fails validation twice)."""
    name = brand.strip()
    if not name:
        raise ValueError("Type a brand name")
    known = load_categories()
    answer = call_llm(
        "expand_competitors",
        name,
        _suggestion_schema(name),
        client=client,
        variables={"categories": ", ".join(known)},
    )
    return CompetitorExpansion(
        category=answer.category,
        competitors=_dedupe(answer.competitors, drop=name),
        adjacent_categories=[
            c
            for c in dict.fromkeys(answer.adjacent_categories)
            if c in known and c != answer.category
        ],
        cooldown_days=answer.cooldown_days,
        name_variants=_dedupe([name, *answer.name_variants]),
    )


def add_sponsor(
    conn: sqlite3.Connection, org_id: int, data: SponsorCreate, *, by_user: bool = False
) -> tuple[Sponsor, bool]:
    """Returns the sponsor and whether it was created. An existing brand is updated.
    `by_user` marks the brand as added by hand, a roster sponsor (#182); an update never
    clears the mark. Raises `UnknownCategoryError` for a category outside the shared list."""
    check_categories(data.category, data.adjacent_categories)
    changes: dict[str, object] = {"brand": data.brand.strip()}
    if "name_variants" in data.model_fields_set:
        changes["name_variants"] = _clean_names(data.name_variants)
    data = data.model_copy(update=changes)
    values = (
        data.category,
        json.dumps(data.competitors, ensure_ascii=False),
        json.dumps(data.adjacent_categories, ensure_ascii=False),
        data.cooldown_days,
        data.budget_tier,
        data.age_restriction,
        int(data.is_ecosystem_partner),
        json.dumps(data.name_variants, ensure_ascii=False),
        data.notes,
    )
    existing = conn.execute(
        "SELECT id FROM sponsor_catalog WHERE org_id = ? AND brand = ?", (org_id, data.brand)
    ).fetchone()
    if existing:
        sponsor_id: int = existing["id"]
        conn.execute(
            "UPDATE sponsor_catalog SET category = ?, competitors_json = ?,"
            " adjacent_categories_json = ?, cooldown_days = ?, budget_tier = ?,"
            " age_restriction = COALESCE(?, age_restriction), is_ecosystem_partner = ?,"
            " name_variants_json = CASE WHEN ? THEN ? ELSE name_variants_json END,"
            " notes = COALESCE(?, notes), added_by_user = MAX(added_by_user, ?)"
            " WHERE id = ?",
            (
                *values[:7],
                "name_variants" in data.model_fields_set,
                values[7],
                values[8],
                int(by_user),
                sponsor_id,
            ),
        )
    else:
        sponsor_id = _lastrowid(
            conn.execute(
                "INSERT INTO sponsor_catalog (category, competitors_json,"
                " adjacent_categories_json, cooldown_days, budget_tier, age_restriction,"
                " is_ecosystem_partner, name_variants_json, notes, org_id, brand,"
                " added_by_user)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, org_id, data.brand, int(by_user)),
            )
        )
    conn.commit()
    row = conn.execute(SPONSOR_SELECT + " WHERE s.id = ?", (sponsor_id,)).fetchone()
    return _sponsor(row), existing is None


def list_sponsors(
    conn: sqlite3.Connection, org_id: int, *, roster_only: bool = False, with_roster: bool = True
) -> list[Sponsor]:
    """The org's catalog by brand name, with roster status and paid-post counts. Every brand
    by default (Script-to-Sponsors proposes market brands); `roster_only` keeps the roster
    sponsors (#182). `with_roster=False` skips the paid-post count, for the callers that only
    need the catalog (roster fields are then None); `roster_only` needs it."""
    where = " WHERE s.org_id = ?" + (f" AND {ROSTER_SPONSOR}" if roster_only else "")
    select = SPONSOR_SELECT if with_roster or roster_only else "SELECT s.* FROM sponsor_catalog s"
    rows = conn.execute(select + where + " ORDER BY s.brand COLLATE NOCASE, s.id", (org_id,))
    return [_sponsor(r) for r in rows]


def _clean_names(names: list[str]) -> list[str]:
    return [n.strip() for n in names if n.strip()]


def sponsor_clash(
    conn: sqlite3.Connection, org_id: int, names: list[str], *, exclude_id: int | None = None
) -> str | None:
    """The first of `names` that equals the brand or a name variant of a catalog entry other
    than `exclude_id`, under `fold`: the same match `find_sponsor` resolves a brand by."""
    for name in names:
        found = find_sponsor(conn, org_id, name)
        if found is None or found.id == exclude_id:
            continue
        if fold(name) in {fold(n) for n in (found.brand, *found.name_variants)}:
            return name
    return None


def get_sponsor(conn: sqlite3.Connection, org_id: int, sponsor_id: int) -> Sponsor | None:
    row = conn.execute(
        SPONSOR_SELECT + " WHERE s.id = ? AND s.org_id = ?", (sponsor_id, org_id)
    ).fetchone()
    return _sponsor(row) if row else None


def update_sponsor(
    conn: sqlite3.Connection, org_id: int, sponsor_id: int, data: SponsorUpdate
) -> Sponsor | None:
    """Merges the fields that are not `None`. None when the sponsor is not in the org. Raises
    `SponsorExistsError` when a rename lands on another brand, `UnknownCategoryError` for a
    category outside the shared list."""
    current = get_sponsor(conn, org_id, sponsor_id)
    if current is None:
        return None
    changes = data.model_dump(exclude_none=True)
    check_categories(data.category, data.adjacent_categories)
    if data.brand is not None:
        changes["brand"] = data.brand.strip()
    if data.name_variants is not None:
        changes["name_variants"] = _clean_names(data.name_variants)
    claimed = [
        *([changes["brand"]] if "brand" in changes else []),
        *changes.get("name_variants", []),
    ]
    clash = sponsor_clash(conn, org_id, claimed, exclude_id=sponsor_id)
    if clash is not None:
        raise SponsorExistsError(clash)
    merged = current.model_copy(update=changes)
    conn.execute(
        "UPDATE sponsor_catalog SET brand = ?, category = ?, competitors_json = ?,"
        " adjacent_categories_json = ?, cooldown_days = ?, budget_tier = ?,"
        " age_restriction = ?, is_ecosystem_partner = ?, name_variants_json = ?, notes = ?"
        " WHERE id = ?",
        (
            merged.brand,
            merged.category,
            json.dumps(merged.competitors, ensure_ascii=False),
            json.dumps(merged.adjacent_categories, ensure_ascii=False),
            merged.cooldown_days,
            merged.budget_tier,
            merged.age_restriction,
            int(merged.is_ecosystem_partner),
            json.dumps(merged.name_variants, ensure_ascii=False),
            merged.notes,
            sponsor_id,
        ),
    )
    conn.commit()
    return get_sponsor(conn, org_id, sponsor_id)


def delete_sponsor(conn: sqlite3.Connection, org_id: int, sponsor_id: int) -> bool:
    """False when the sponsor is not in the org."""
    cur = conn.execute(
        "DELETE FROM sponsor_catalog WHERE id = ? AND org_id = ?", (sponsor_id, org_id)
    )
    conn.commit()
    return cur.rowcount > 0


# --- Creators ----------------------------------------------------------------------------


def _creator_summary(conn: sqlite3.Connection, creator_id: int) -> CreatorSummary:
    return creator_summary(conn, creator_id, date.today())


def add_creator(
    conn: sqlite3.Connection, org_id: int, data: CreatorCreate
) -> tuple[CreatorSummary, bool]:
    """Returns the creator and whether it was created. An existing name is updated."""
    if (
        data.entity_id is not None
        and not conn.execute(
            "SELECT 1 FROM entities WHERE id = ? AND org_id = ?", (data.entity_id, org_id)
        ).fetchone()
    ):
        raise EntityNotFoundError(data.entity_id)
    values = (
        data.entity_id,
        int(data.is_roster),
        data.youtube_channel_id,
        data.youtube_handle,
        data.tiktok_handle,
        data.instagram_handle,
        data.notes,
    )
    existing = conn.execute(
        "SELECT id FROM creators WHERE org_id = ? AND name = ?", (org_id, data.name)
    ).fetchone()
    if existing:
        creator_id: int = existing["id"]
        conn.execute(
            "UPDATE creators SET entity_id = COALESCE(?, entity_id), is_roster = ?,"
            " youtube_channel_id = COALESCE(?, youtube_channel_id),"
            " youtube_handle = COALESCE(?, youtube_handle),"
            " tiktok_handle = COALESCE(?, tiktok_handle),"
            " instagram_handle = COALESCE(?, instagram_handle), notes = COALESCE(?, notes)"
            " WHERE id = ?",
            (*values, creator_id),
        )
    else:
        creator_id = _lastrowid(
            conn.execute(
                "INSERT INTO creators (entity_id, is_roster, youtube_channel_id,"
                " youtube_handle, tiktok_handle, instagram_handle, notes, org_id, name,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, org_id, data.name, _now()),
            )
        )
    conn.commit()
    return _creator_summary(conn, creator_id), existing is None


_HANDLE_URL = {
    "youtube": re.compile(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/@([^/?#\s]+)", re.I),
    "tiktok": re.compile(r"^(?:https?://)?(?:www\.|m\.)?tiktok\.com/@([^/?#\s]+)", re.I),
}


def normalize_handle(value: str | None, site: Literal["youtube", "tiktok"]) -> str | None:
    """`x`, `@x` and a profile URL (`https://www.youtube.com/@x`, `tiktok.com/@x`) all give
    `@x`. Blank gives None."""
    text = (value or "").strip()
    if match := _HANDLE_URL[site].match(text):
        text = match.group(1)
    text = text.lstrip("@").strip()
    return f"@{text}" if text else None


def create_creator(
    conn: sqlite3.Connection, org_id: int, data: CreatorCreate, youtube: YouTubeClient | None
) -> CreatorSummary:
    """A new creator, saved `pending`, with its handles normalized and its YouTube channel
    resolved (1 unit) unless a channel ID is given. Nothing is saved when a check fails:
    `ValueError("Type a name")`, `CreatorExistsError`, `EntityNotFoundError`, `NoHandleError`,
    `HandleNotFoundError`, `YouTubeKeyMissingError`, and the client's `YouTubeError` and
    `CacheMissError`."""
    name = data.name.strip()
    if not name:
        raise ValueError("Type a name")
    for row in conn.execute("SELECT name FROM creators WHERE org_id = ?", (org_id,)):
        if fold(row["name"]) == fold(name):
            raise CreatorExistsError(row["name"])
    if (
        data.entity_id is not None
        and not conn.execute(
            "SELECT 1 FROM entities WHERE id = ? AND org_id = ?", (data.entity_id, org_id)
        ).fetchone()
    ):
        raise EntityNotFoundError(data.entity_id)
    youtube_handle = normalize_handle(data.youtube_handle, "youtube")
    tiktok_handle = normalize_handle(data.tiktok_handle, "tiktok")
    channel_id = (data.youtube_channel_id or "").strip() or None
    if not (youtube_handle or channel_id or tiktok_handle):
        raise NoHandleError()
    if youtube_handle and not channel_id:
        if youtube is None:
            raise YouTubeKeyMissingError("YOUTUBE_API_KEY is not set")
        channel_id = youtube.resolve_channel_id(youtube_handle)
        if channel_id is None:
            raise HandleNotFoundError(youtube_handle)
    clean = data.model_copy(
        update={
            "name": name,
            "youtube_handle": youtube_handle,
            "youtube_channel_id": channel_id,
            "tiktok_handle": tiktok_handle,
        }
    )
    creator, _ = add_creator(conn, org_id, clean)
    return creator


# --- CSV imports -------------------------------------------------------------------------


def _rows(text: str, required: tuple[str, ...]) -> list[dict[str, str]]:
    """Parses CSV text: strips a leading BOM (Excel writes one) and skips blank lines."""
    reader = csv.DictReader(io.StringIO(text.removeprefix("﻿")))
    headers = [h.strip() for h in reader.fieldnames or []]
    for column in required:
        if column not in headers:
            raise ValueError(f"missing column: {column}")
    reader.fieldnames = headers
    return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


def _blank_to_none(value: str | None) -> str | None:
    return value or None


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(";") if part.strip()]


def _handle_key(value: str | None) -> str | None:
    text = (value or "").strip().lstrip("@").strip().casefold()
    return text or None


def _creator_by_handle(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: str | None,
    tiktok: str | None,
    instagram: str | None,
) -> str | None:
    """The name of the org's creator with the same YouTube, TikTok or Instagram handle (`@`
    and case ignored), so a creator renamed in the app is not imported a second time."""
    wanted = {
        "youtube_handle": _handle_key(youtube),
        "tiktok_handle": _handle_key(tiktok),
        "instagram_handle": _handle_key(instagram),
    }
    wanted = {column: key for column, key in wanted.items() if key}
    if not wanted:
        return None
    for row in conn.execute(
        "SELECT name, youtube_handle, tiktok_handle, instagram_handle FROM creators"
        " WHERE org_id = ? ORDER BY id",
        (org_id,),
    ):
        if any(_handle_key(row[column]) == key for column, key in wanted.items()):
            return str(row["name"])
    return None


def import_creator_rows(
    conn: sqlite3.Connection, org_id: int, text: str, *, force_watchlist: bool = False
) -> tuple[ImportCounts, list[int]]:
    """Columns: name, agency, is_roster, the four handles, notes. `agency` is matched to an
    entity by name (created with kind `agency` if absent). YouTube and TikTok handles are
    normalized to `@x`. `force_watchlist` makes every row a watchlist creator. Returns the
    counts and the ids of the creators it created or updated, in file order. Raises
    `ValueError` for a missing `name` column."""
    counts = ImportCounts(created=0, updated=0, skipped=0, errors=[])
    touched: list[int] = []
    for number, row in enumerate(_rows(text, ("name",)), start=1):
        if not row.get("name"):
            counts.skipped += 1
            counts.errors.append(f"row {number}: missing name")
            continue
        entity_id = None
        if row.get("agency"):
            entity, _ = add_entity(conn, org_id, EntityCreate(name=row["agency"], kind="agency"))
            entity_id = entity.id
        youtube_handle = normalize_handle(row.get("youtube_handle"), "youtube")
        tiktok_handle = normalize_handle(row.get("tiktok_handle"), "tiktok")
        instagram_handle = _blank_to_none(row.get("instagram_handle"))
        # An existing creator is found by handle first, then by name: a creator renamed in
        # the app keeps its name and is updated, not duplicated.
        name = (
            _creator_by_handle(conn, org_id, youtube_handle, tiktok_handle, instagram_handle)
            or row["name"]
        )
        is_roster = row.get("is_roster", "").lower() not in FALSE_WORDS and not force_watchlist
        if (
            force_watchlist
            and conn.execute(
                "SELECT 1 FROM creators WHERE org_id = ? AND name = ? AND is_roster = 1",
                (org_id, name),
            ).fetchone()
        ):
            is_roster = True  # a watchlist import never demotes a roster creator
        data = CreatorCreate(
            name=name,
            is_roster=is_roster,
            entity_id=entity_id,
            youtube_channel_id=_blank_to_none(row.get("youtube_channel_id")),
            youtube_handle=youtube_handle,
            tiktok_handle=tiktok_handle,
            instagram_handle=instagram_handle,
            notes=_blank_to_none(row.get("notes")),
        )
        creator, created = add_creator(conn, org_id, data)
        touched.append(creator.id)
        if created:
            counts.created += 1
        else:
            counts.updated += 1
    return counts, touched


def import_creators_csv(
    conn: sqlite3.Connection, org_id: int, text: str, *, force_watchlist: bool = False
) -> ImportCounts:
    """`import_creator_rows` without the ids."""
    return import_creator_rows(conn, org_id, text, force_watchlist=force_watchlist)[0]


def import_sponsors_csv(
    conn: sqlite3.Connection, org_id: int, text: str, *, by_user: bool = False
) -> ImportCounts:
    """Columns: brand, category, competitors, adjacent_categories (`;`-separated),
    cooldown_days (blank → 60), budget_tier, age_restriction, is_ecosystem_partner, notes. `by_user`
    marks every row as added by hand (the Setup import; the seed script leaves it off)."""
    counts = ImportCounts(created=0, updated=0, skipped=0, errors=[])
    for number, row in enumerate(_rows(text, ("brand", "category")), start=1):
        if not row.get("brand"):
            counts.skipped += 1
            counts.errors.append(f"row {number}: missing brand")
            continue
        try:
            data = SponsorCreate.model_validate(
                {
                    "brand": row["brand"],
                    "category": row["category"],
                    "competitors": _split(row.get("competitors", "")),
                    "adjacent_categories": _split(row.get("adjacent_categories", "")),
                    "cooldown_days": row.get("cooldown_days") or 60,
                    "budget_tier": row.get("budget_tier") or "mid",
                    "age_restriction": _blank_to_none(row.get("age_restriction")),
                    "is_ecosystem_partner": row.get("is_ecosystem_partner", "").lower()
                    in TRUE_WORDS,
                    "notes": _blank_to_none(row.get("notes")),
                }
            )
        except ValidationError as error:
            counts.skipped += 1
            counts.errors.append(f"row {number}: {error}".splitlines()[0])
            continue
        try:
            _, created = add_sponsor(conn, org_id, data, by_user=by_user)
        except UnknownCategoryError as error:
            counts.skipped += 1
            counts.errors.append(f"row {number}: unknown category {error.args[0]}")
            continue
        if created:
            counts.created += 1
        else:
            counts.updated += 1
    return counts
