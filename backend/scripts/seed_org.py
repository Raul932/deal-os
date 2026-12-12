"""Create the demo organization and load its setup data from backend/seed/. Safe to run again:
every row is upserted by organization and name. Writes only through app/services/orgs.py.

Run from backend/:  uv run python -m scripts.seed_org
"""

import sqlite3
from datetime import date
from pathlib import Path

from app.config import SEED_DIR
from app.models.db import connect, create_tables
from app.models.schemas import EntityCreate, EntityKind, ImportCounts
from app.services.orgs import (
    add_entity,
    create_org,
    get_org_by_slug,
    import_creator_rows,
    import_creators_csv,
    import_sponsors_csv,
    slugify,
)
from app.services.own_assets import import_config
from app.services.watchlist import record_manual_reasons

DEMO_ORG_NAME = "Global Records Group"
DEMO_ENTITIES: tuple[tuple[str, EntityKind], ...] = (
    ("Global Records", "label"),
    ("Selly Media Network", "agency"),
    ("Vidra Productions", "production_company"),
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def seed_demo_org(
    conn: sqlite3.Connection, seed_dir: Path = SEED_DIR
) -> dict[str, ImportCounts | None]:
    """Gets or creates the demo organization, adds its own brands, then imports creators,
    the optional watchlist (every row a watchlist creator) and the sponsor catalog. A newly
    created organization also gets its events from `internal_assets.yaml` (#138); an existing
    one keeps the events edited in the app."""
    org = get_org_by_slug(conn, slugify(DEMO_ORG_NAME))
    if org is None:
        org = create_org(conn, DEMO_ORG_NAME)
        import_config(conn, slug=org.slug)
        conn.commit()
    for name, kind in DEMO_ENTITIES:
        add_entity(conn, org.id, EntityCreate(name=name, kind=kind))
    creators = import_creators_csv(conn, org.id, _read(seed_dir / "creators.csv"))
    watchlist_path = seed_dir / "watchlist.csv"
    watchlist: ImportCounts | None = None
    if watchlist_path.is_file():
        watchlist, touched = import_creator_rows(
            conn, org.id, _read(watchlist_path), force_watchlist=True
        )
        record_manual_reasons(conn, org.id, touched, date.today())
    return {
        "creators": creators,
        "watchlist": watchlist,
        "sponsors": import_sponsors_csv(conn, org.id, _read(seed_dir / "brands.csv")),
    }


def main() -> None:
    conn = connect()
    try:
        create_tables(conn)
        counts = seed_demo_org(conn)
        org = get_org_by_slug(conn, slugify(DEMO_ORG_NAME))
    finally:
        conn.close()
    assert org is not None
    for key, result in counts.items():
        if result is None:
            print(f"{key}.csv not found in backend/seed: skipped")
            continue
        print(
            f"{key}: created {result.created}, updated {result.updated}, skipped {result.skipped}"
        )
        for error in result.errors:
            print(f"  {error}")
    print(f"Demo organization id: {org.id} (send it as X-Org-Id)")


if __name__ == "__main__":
    main()
