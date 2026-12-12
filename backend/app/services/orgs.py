"""Organizations and their setup data. The only code that writes organizations, entities,
sponsors and creators: the API and `scripts/seed_org.py` both go through it."""

import csv
import io
import json
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime

from pydantic import ValidationError

from app.models.schemas import (
    CreatorCreate,
    CreatorSummary,
    Entity,
    EntityCreate,
    Handles,
    ImportCounts,
    Organization,
    Sponsor,
    SponsorCreate,
)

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


class EntityNotFoundError(ValueError):
    """The entity does not exist in this organization."""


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


def _lastrowid(cur: sqlite3.Cursor) -> int:
    assert cur.lastrowid is not None
    return cur.lastrowid


# --- Entities ----------------------------------------------------------------------------


def add_entity(conn: sqlite3.Connection, org_id: int, data: EntityCreate) -> tuple[Entity, bool]:
    """Returns the entity and whether it was created. An existing name is left unchanged."""
    row = conn.execute(
        "SELECT id, name, kind FROM entities WHERE org_id = ? AND name = ?", (org_id, data.name)
    ).fetchone()
    if row:
        return Entity(id=row["id"], name=row["name"], kind=row["kind"]), False
    cur = conn.execute(
        "INSERT INTO entities (org_id, name, kind) VALUES (?, ?, ?)",
        (org_id, data.name, data.kind),
    )
    conn.commit()
    return Entity(id=_lastrowid(cur), name=data.name, kind=data.kind), True


# --- Sponsors ----------------------------------------------------------------------------


def _sponsor(row: sqlite3.Row) -> Sponsor:
    return Sponsor(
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


def add_sponsor(conn: sqlite3.Connection, org_id: int, data: SponsorCreate) -> tuple[Sponsor, bool]:
    """Returns the sponsor and whether it was created. An existing brand is updated."""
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
            " notes = COALESCE(?, notes)"
            " WHERE id = ?",
            (
                *values[:7],
                "name_variants" in data.model_fields_set,
                values[7],
                values[8],
                sponsor_id,
            ),
        )
    else:
        sponsor_id = _lastrowid(
            conn.execute(
                "INSERT INTO sponsor_catalog (category, competitors_json,"
                " adjacent_categories_json, cooldown_days, budget_tier, age_restriction,"
                " is_ecosystem_partner, name_variants_json, notes, org_id, brand)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, org_id, data.brand),
            )
        )
    conn.commit()
    row = conn.execute("SELECT * FROM sponsor_catalog WHERE id = ?", (sponsor_id,)).fetchone()
    return _sponsor(row), existing is None


# --- Creators ----------------------------------------------------------------------------


def _creator_summary(conn: sqlite3.Connection, creator_id: int) -> CreatorSummary:
    row = conn.execute(
        "SELECT c.*, e.name AS entity_name,"
        " (SELECT COUNT(*) FROM brand_exposures b"
        "   WHERE b.creator_id = c.id AND b.exposure_type = 'paid_ad') AS paid_exposures_count"
        " FROM creators c LEFT JOIN entities e ON e.id = c.entity_id WHERE c.id = ?",
        (creator_id,),
    ).fetchone()
    return CreatorSummary(
        id=row["id"],
        name=row["name"],
        entity_id=row["entity_id"],
        entity_name=row["entity_name"],
        is_roster=bool(row["is_roster"]),
        handles=Handles(
            youtube_channel_id=row["youtube_channel_id"],
            youtube_handle=row["youtube_handle"],
            tiktok_handle=row["tiktok_handle"],
            instagram_handle=row["instagram_handle"],
        ),
        avatar_url=row["avatar_url"],
        median_views_10=row["median_views_10"],
        comments_to_views=row["comments_to_views"],
        default_cpm_eur=row["default_cpm_eur"],
        audience_source=row["audience_source"],
        index_status=row["index_status"],
        index_error=row["index_error"],
        paid_exposures_count=row["paid_exposures_count"],
        # Cooldowns need the sponsor catalog's windows; computed by the creators issue (#52).
        active_cooldowns_count=0,
    )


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


def import_creators_csv(
    conn: sqlite3.Connection, org_id: int, text: str, *, force_watchlist: bool = False
) -> ImportCounts:
    """Columns: name, agency, is_roster, the four handles, notes. `agency` is matched to an
    entity by name (created with kind `agency` if absent). `force_watchlist` makes every row
    a watchlist creator."""
    counts = ImportCounts(created=0, updated=0, skipped=0, errors=[])
    for number, row in enumerate(_rows(text, ("name",)), start=1):
        if not row.get("name"):
            counts.skipped += 1
            counts.errors.append(f"row {number}: missing name")
            continue
        entity_id = None
        if row.get("agency"):
            entity, _ = add_entity(conn, org_id, EntityCreate(name=row["agency"], kind="agency"))
            entity_id = entity.id
        is_roster = row.get("is_roster", "").lower() not in FALSE_WORDS and not force_watchlist
        if (
            force_watchlist
            and conn.execute(
                "SELECT 1 FROM creators WHERE org_id = ? AND name = ? AND is_roster = 1",
                (org_id, row["name"]),
            ).fetchone()
        ):
            is_roster = True  # a watchlist import never demotes a roster creator
        data = CreatorCreate(
            name=row["name"],
            is_roster=is_roster,
            entity_id=entity_id,
            youtube_channel_id=_blank_to_none(row.get("youtube_channel_id")),
            youtube_handle=_blank_to_none(row.get("youtube_handle")),
            tiktok_handle=_blank_to_none(row.get("tiktok_handle")),
            instagram_handle=_blank_to_none(row.get("instagram_handle")),
            notes=_blank_to_none(row.get("notes")),
        )
        _, created = add_creator(conn, org_id, data)
        if created:
            counts.created += 1
        else:
            counts.updated += 1
    return counts


def import_sponsors_csv(conn: sqlite3.Connection, org_id: int, text: str) -> ImportCounts:
    """Columns: brand, category, competitors, adjacent_categories (`;`-separated),
    cooldown_days (blank → 60), budget_tier, age_restriction, is_ecosystem_partner, notes."""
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
        _, created = add_sponsor(conn, org_id, data)
        if created:
            counts.created += 1
        else:
            counts.updated += 1
    return counts
