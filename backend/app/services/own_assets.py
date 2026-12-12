"""The organization's own assets (#138): the events it runs and its catalog tracks, in the
`own_assets` table. The Vault creates, edits and deletes them; Tier 2 offers the events
(`internal_assets.owned_events`) and a production's analysis places them in scenes
(`internal_assets.place_internal_assets`). `config/internal_assets.yaml` is read once, by
`import_config`, when the table is created."""

import json
import logging
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, TypeAdapter

from app.config import load_categories
from app.models.schemas import (
    CategoriesSource,
    DealRef,
    OwnAsset,
    OwnAssetCreate,
    OwnAssetKind,
    OwnAssetUpdate,
    SceneFit,
    TrackCandidate,
)
from app.services.detection import fold
from app.services.internal_assets import load_internal_assets
from app.services.orgs import brand_key
from app.services.pricing import cents

logger = logging.getLogger(__name__)

_NAMES = TypeAdapter(list[str])
_REASONS = TypeAdapter(dict[str, str])

# Events first, then catalog tracks.
KIND_ORDER: tuple[OwnAssetKind, ...] = ("owned_event", "music_sync")


class AssetRow(BaseModel):
    """One `own_assets` row."""

    id: int
    org_id: int
    key: str
    kind: OwnAssetKind
    name: str
    description: str
    price_eur: float
    partners: list[str]
    content_item_id: int | None
    creator_id: int | None
    theme: str | None
    categories: list[str]
    categories_source: CategoriesSource
    category_reasons: dict[str, str] = {}  # category → why the song suits it (#141)


class AssetInvalid(ValueError):
    """The asset or the change is not valid (422)."""


class AssetConflict(ValueError):
    """The change clashes with another asset (409)."""


_SELECT = (
    "SELECT id, org_id, key, kind, name, description, price_eur, partners_json,"
    " content_item_id, creator_id, theme, categories_json, categories_source,"
    " category_reasons_json FROM own_assets"
)


def _asset(row: sqlite3.Row) -> AssetRow:
    return AssetRow(
        id=row["id"],
        org_id=row["org_id"],
        key=row["key"],
        kind=row["kind"],
        name=row["name"],
        description=row["description"],
        price_eur=row["price_eur"],
        partners=_NAMES.validate_json(row["partners_json"]),
        content_item_id=row["content_item_id"],
        creator_id=row["creator_id"],
        theme=row["theme"],
        categories=_NAMES.validate_json(row["categories_json"]),
        categories_source=row["categories_source"],
        category_reasons=_REASONS.validate_json(row["category_reasons_json"]),
    )


def list_assets(conn: sqlite3.Connection, org_id: int) -> list[AssetRow]:
    """The organization's assets: events, then catalog tracks, each by id. A row of a kind the
    Vault does not hold is left out."""
    rows = conn.execute(f"{_SELECT} WHERE org_id = ? ORDER BY id", (org_id,)).fetchall()
    assets = [_asset(row) for row in rows if row["kind"] in KIND_ORDER]
    return sorted(assets, key=lambda a: KIND_ORDER.index(a.kind))


def get_asset(conn: sqlite3.Connection, org_id: int, asset_id: int) -> AssetRow | None:
    row: sqlite3.Row | None = conn.execute(
        f"{_SELECT} WHERE id = ? AND org_id = ?", (asset_id, org_id)
    ).fetchone()
    return _asset(row) if row is not None and row["kind"] in KIND_ORDER else None


def _name(name: str) -> str:
    trimmed = name.strip()
    if not trimmed:
        raise AssetInvalid("Type a name")
    return trimmed


def _partners(names: Sequence[str]) -> list[str]:
    """Trimmed, blanks dropped, one per brand in any spelling (the first kept)."""
    kept: dict[str, str] = {}
    for name in names:
        trimmed = name.strip()
        if trimmed:
            kept.setdefault(brand_key(trimmed), trimmed)
    return list(kept.values())


def _track_video(
    conn: sqlite3.Connection, org_id: int, content_item_id: int, asset_id: int | None = None
) -> int:
    """The creator of a YouTube video of one of the organization's roster artists signed to a
    label (the videos `track_candidates` lists); refuses a video that is already a track."""
    row = conn.execute(
        "SELECT c.id FROM content_items ci JOIN creators c ON c.id = ci.creator_id"
        " JOIN entities e ON e.id = c.entity_id"
        " WHERE ci.id = ? AND c.org_id = ? AND ci.platform = 'youtube'"
        " AND c.is_roster = 1 AND e.kind = 'label'",
        (content_item_id, org_id),
    ).fetchone()
    if row is None:
        raise AssetInvalid("Pick a video of one of your artists")
    taken = conn.execute(
        "SELECT 1 FROM own_assets WHERE org_id = ? AND content_item_id = ? AND id IS NOT ?",
        (org_id, content_item_id, asset_id),
    ).fetchone()
    if taken is not None:
        raise AssetConflict("That track is already in the Vault")
    creator_id: int = row["id"]
    return creator_id


def create_asset(
    conn: sqlite3.Connection, org_id: int, data: OwnAssetCreate, now: datetime
) -> AssetRow:
    """Saves a new event or track with the key `asset-<id>`. The name is trimmed and the price
    rounded to cents; partners are kept for an event only, trimmed and one per brand. A
    track may name one YouTube video of the organization's creators, once."""
    name = _name(data.name)
    price = cents(data.price_eur)
    if price <= 0:
        raise AssetInvalid("price_eur must be at least 0.01")
    partners = _partners(data.partners) if data.kind == "owned_event" else []
    if data.content_item_id is not None and data.kind != "music_sync":
        raise AssetInvalid("Only a catalog track links a video")
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")  # the video check and the insert are one step
        creator_id = (
            _track_video(conn, org_id, data.content_item_id)
            if data.content_item_id is not None
            else None
        )
        try:
            cursor = conn.execute(
                "INSERT INTO own_assets (org_id, key, kind, name, description, price_eur,"
                " partners_json, content_item_id, creator_id, created_at)"
                " VALUES (?, '', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    org_id,
                    data.kind,
                    name,
                    data.description.strip(),
                    price,
                    json.dumps(partners, ensure_ascii=False),
                    data.content_item_id,
                    creator_id,
                    now.isoformat(),
                ),
            )
        except sqlite3.IntegrityError:
            raise AssetConflict("That track is already in the Vault") from None
        asset_id = cursor.lastrowid
        assert asset_id is not None
        conn.execute("UPDATE own_assets SET key = ? WHERE id = ?", (f"asset-{asset_id}", asset_id))
    asset = get_asset(conn, org_id, asset_id)
    assert asset is not None
    return asset


def update_asset(
    conn: sqlite3.Connection, org_id: int, asset_id: int, data: OwnAssetUpdate
) -> AssetRow | None:
    """Changes the fields sent; None outside the organization. Partners are for an event
    only, categories for a track only: categories must be known sponsor categories and are
    then marked as set by hand, and a removed category's reason is dropped."""
    asset = get_asset(conn, org_id, asset_id)
    if asset is None:
        return None
    sets: dict[str, object] = {}
    if data.name is not None:
        sets["name"] = _name(data.name)
    if data.description is not None:
        sets["description"] = data.description.strip()
    if data.price_eur is not None:
        price = cents(data.price_eur)
        if price <= 0:
            raise AssetInvalid("price_eur must be at least 0.01")
        sets["price_eur"] = price
    if data.partners is not None:
        if asset.kind != "owned_event":
            raise AssetInvalid("Only an event has partner brands")
        sets["partners_json"] = json.dumps(_partners(data.partners), ensure_ascii=False)
    if data.categories is not None:
        if asset.kind != "music_sync":
            raise AssetInvalid("Only a catalog track has categories")
        known = set(load_categories())
        unknown = sorted({c for c in data.categories if c not in known})
        if unknown:
            raise AssetInvalid(f"Unknown category: {', '.join(unknown)}")
        categories = list(dict.fromkeys(data.categories))
        sets["categories_json"] = json.dumps(categories)
        sets["categories_source"] = "user"
        # A removed category takes its reason along; an added one has none until a reading.
        kept = {c: r for c, r in asset.category_reasons.items() if c in categories}
        sets["category_reasons_json"] = json.dumps(kept, ensure_ascii=False)
    if sets:
        columns = ", ".join(f"{column} = ?" for column in sets)
        with conn:
            conn.execute(
                f"UPDATE own_assets SET {columns} WHERE id = ? AND org_id = ?",
                (*sets.values(), asset_id, org_id),
            )
    return get_asset(conn, org_id, asset_id)


def delete_asset(conn: sqlite3.Connection, org_id: int, asset_id: int) -> bool:
    """Deletes the asset; False outside the organization. Saved deals keep it in their Tier 2,
    and internal slots that placed it keep their key."""
    if get_asset(conn, org_id, asset_id) is None:
        return False
    with conn:
        conn.execute("DELETE FROM own_assets WHERE id = ? AND org_id = ?", (asset_id, org_id))
    return True


def import_config(
    conn: sqlite3.Connection, path: Path | None = None, *, slug: str | None = None
) -> int:
    """Copies the `owned_event` entries of `internal_assets.yaml` into `own_assets`, for the
    organizations whose slug is in the file (only `slug`'s when given), keeping each entry's
    id as its key so saved offers still match. An entry already there is skipped. Does not
    commit. Never raises on a bad file: it logs and imports nothing. Returns the rows added.

    Runs when `create_tables` creates the table, and when the seed creates the demo
    organization on a new database (its table was created before the organization)."""
    try:
        skipped: list[str] = []
        entries = load_internal_assets(path, skipped)
    except (ValueError, OSError, yaml.YAMLError) as error:
        logger.warning("internal_assets.yaml unreadable, no events imported: %s", error)
        return 0
    for reason in skipped:
        logger.warning("internal_assets.yaml: skipped %s", reason)
    now = datetime.now(UTC).isoformat()
    added = 0
    for org_slug, items in entries.items():
        if slug is not None and org_slug != slug:
            continue
        org = conn.execute("SELECT id FROM organizations WHERE slug = ?", (org_slug,)).fetchone()
        if org is None:
            continue
        for entry in items:
            if entry.kind != "owned_event":
                continue
            added += conn.execute(
                "INSERT OR IGNORE INTO own_assets (org_id, key, kind, name, description,"
                " price_eur, partners_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    org["id"],
                    entry.id,
                    entry.kind,
                    entry.name,
                    entry.description,
                    cents(entry.base_price_eur),
                    json.dumps(_partners(entry.partners), ensure_ascii=False),
                    now,
                ),
            ).rowcount
    return added


def track_candidates(
    conn: sqlite3.Connection, org_id: int, query: str, limit: int = 20
) -> list[TrackCandidate]:
    """YouTube videos of the organization's roster creators signed to a label, most viewed
    first, whose title holds `query` (case and diacritics ignored; empty = all). A video that
    is already one of the organization's tracks is left out."""
    rows = conn.execute(
        "SELECT ci.id, ci.title, ci.views, ci.url, c.name FROM content_items ci"
        " JOIN creators c ON c.id = ci.creator_id JOIN entities e ON e.id = c.entity_id"
        " WHERE c.org_id = ? AND c.is_roster = 1 AND e.kind = 'label'"
        " AND ci.platform = 'youtube' AND ci.title IS NOT NULL"
        " AND ci.id NOT IN (SELECT content_item_id FROM own_assets"
        "  WHERE org_id = ? AND content_item_id IS NOT NULL)"
        " ORDER BY COALESCE(ci.views, 0) DESC, ci.id",
        (org_id, org_id),
    ).fetchall()
    needle = fold(query.strip())
    found: list[TrackCandidate] = []
    for row in rows:
        if needle and needle not in fold(row["title"]):
            continue
        found.append(
            TrackCandidate(
                content_item_id=row["id"],
                title=row["title"],
                artist=row["name"],
                views=row["views"],
                url=row["url"],
            )
        )
        if len(found) >= limit:
            break
    return found


def scene_fits(conn: sqlite3.Connection, org_id: int) -> dict[str, list[SceneFit]]:
    """For each asset key, the scenes of the organization's productions an analysis placed it
    in (internal slots saved since #138), by production and scene. A rejected placement or one
    in a scene flagged unsafe is left out."""
    rows = conn.execute(
        "SELECT s.asset_key, s.scene_number, s.scene_heading, s.fit_reason, p.id, p.title"
        " FROM placement_slots s JOIN productions p ON p.id = s.production_id"
        " WHERE p.org_id = ? AND s.is_internal = 1 AND s.asset_key IS NOT NULL"
        " AND s.status != 'rejected' AND s.safety_flag = 0"
        " ORDER BY p.id, s.scene_number, s.id",
        (org_id,),
    ).fetchall()
    fits: dict[str, list[SceneFit]] = {}
    for row in rows:
        fits.setdefault(row["asset_key"], []).append(
            SceneFit(
                production_id=row["id"],
                production_title=row["title"],
                scene_number=row["scene_number"],
                scene_heading=row["scene_heading"],
                reason=row["fit_reason"],
            )
        )
    return fits


def to_own_asset(
    conn: sqlite3.Connection, row: AssetRow, deals: list[DealRef], fits: list[SceneFit]
) -> OwnAsset:
    """The asset as the API returns it, with its linked video's artist, views and URL."""
    video = (
        conn.execute(
            "SELECT ci.views, ci.url, c.name FROM content_items ci"
            " JOIN creators c ON c.id = ci.creator_id WHERE ci.id = ?",
            (row.content_item_id,),
        ).fetchone()
        if row.content_item_id is not None
        else None
    )
    return OwnAsset(
        id=row.id,
        key=row.key,
        kind=row.kind,
        name=row.name,
        description=row.description,
        price_eur=row.price_eur,
        partners=row.partners,
        content_item_id=row.content_item_id,
        creator_id=row.creator_id,
        artist=video["name"] if video else None,
        views=video["views"] if video else None,
        url=video["url"] if video else None,
        theme=row.theme,
        categories=row.categories,
        category_reasons=row.category_reasons,
        categories_source=row.categories_source,
        deals=deals,
        fits=fits,
    )
