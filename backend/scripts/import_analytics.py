"""Import YouTube Studio exports (Viewer age, Viewer gender, Geography) as a creator's
"Verified (imported)" audience. Pass the `Table data.csv` of each export (`Datele din tabel.csv`
in a Romanian Studio).

Run from backend/:
  uv run python -m scripts.import_analytics --creator-id 3 age.csv gender.csv geography.csv
"""

import argparse
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from app.config import load_env
from app.models.db import connect, create_tables
from app.models.schemas import Audience, VerifiedVia
from app.services.creators import parse_audience
from app.services.studio_import import StudioImportError, parse_studio_exports
from app.services.verified_audience import save_verified_audience


def import_analytics(
    conn: sqlite3.Connection, creator_id: int, paths: list[Path]
) -> tuple[Audience, VerifiedVia | None]:
    """Stores the imported audience and returns it with the previous `verified_via`."""
    row = conn.execute(
        "SELECT verified_audience_json FROM creators WHERE id = ?", (creator_id,)
    ).fetchone()
    if row is None:
        raise StudioImportError(f"Unknown creator: {creator_id}")
    audience = parse_studio_exports([p.read_text(encoding="utf-8") for p in paths])
    before = parse_audience(row["verified_audience_json"], "verified")
    save_verified_audience(conn, creator_id, audience)
    conn.commit()
    return audience, before.verified_via if before else None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--creator-id", type=int, required=True)
    parser.add_argument("paths", nargs="+", type=Path, help="Studio export CSV files")
    args = parser.parse_args(argv)
    load_env()
    conn = connect()
    try:
        create_tables(conn)
        audience, previous = import_analytics(conn, args.creator_id, args.paths)
    except (StudioImportError, OSError) as error:
        print(error)
        return 1
    finally:
        conn.close()
    share = audience.age_band_shares["13-17"] * 100
    print(f"Imported audience for creator {args.creator_id} (13-17: {share:.1f}%)")
    if previous == "oauth":
        print("Replaced an oauth audience")
    return 0


if __name__ == "__main__":
    sys.exit(main())
