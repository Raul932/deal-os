"""Ingest creators' latest 50 YouTube videos, TikTok posts and Instagram posts (TikTok and
Instagram from data/imports/ when a file is there). Every external call is cached under
data/cache/, so a second run makes none. Exits 1 if any creator failed.

Run from backend/:
  uv run python -m scripts.ingest "Erika Isac" Selly
  uv run python -m scripts.ingest --roster [--watchlist] [--org SLUG] [--refresh]
"""

import argparse
import os
import sys
from collections.abc import Sequence

from app.config import load_env
from app.models.db import connect, create_tables
from app.services import cache
from app.services.brand_contacts import import_contacts_file
from app.services.ingest import IngestReport, ingest_creator, select_creators
from app.services.orgs import get_org_by_slug, slugify
from app.services.youtube import YouTubeClient
from scripts.seed_org import DEMO_ORG_NAME


def _line(r: IngestReport) -> str:
    if r.error:
        return f"{r.creator}: FAILED: {r.error}"
    ratio = f"{r.comments_to_views:.4f}" if r.comments_to_views is not None else "-"
    line = (
        f"{r.creator}: youtube {r.youtube}, tiktok {r.tiktok}, instagram {r.instagram}, "
        f"median_views_10 {r.median_views_10}, comments_to_views {ratio}"
    )
    return "".join([line, *(f"\n  WARNING: {w}" for w in r.warnings)])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive)")
    parser.add_argument("--roster", action="store_true", help="every roster creator")
    parser.add_argument("--watchlist", action="store_true", help="every watchlist creator")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="refetch and overwrite the cache")
    args = parser.parse_args(argv)
    names: list[str] = args.names

    load_env()
    cache.reset_stats()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 1
        try:
            creators = select_creators(
                conn, org.id, names, roster=args.roster, watchlist=args.watchlist
            )
        except ValueError as error:
            print(error)
            return 1
        if not creators:
            print("no creators selected: pass names, --roster or --watchlist")
            return 1
        key = os.environ.get("YOUTUBE_API_KEY") or None
        youtube = YouTubeClient(key, refresh=args.refresh) if key else None
        token = os.environ.get("APIFY_TOKEN") or None
        reports = [
            ingest_creator(conn, row, youtube, token, refresh=args.refresh) for row in creators
        ]
        contact_warnings: list[str] = []
        contacts = import_contacts_file(conn, org.id, contact_warnings)
    finally:
        conn.close()
    for report in reports:
        print(_line(report))
    print(f"brand contacts imported: {contacts}")
    for warning in contact_warnings:
        print(f"  contact skipped: {warning}")
    print(f"external calls: {cache.stats.misses}")
    return 1 if any(r.error for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
