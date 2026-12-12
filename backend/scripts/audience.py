"""Estimate creators' audiences from the top comments of their newest YouTube videos (stored in
ChromaDB). Run after scripts.ingest. Every external call is cached under data/cache/, so a
second run makes none. Exits 1 if any creator failed.

Run from backend/:
  uv run python -m scripts.audience "Erika Isac" Selly
  uv run python -m scripts.audience --roster [--watchlist] [--org SLUG] [--refresh]
"""

import argparse
import os
import sys
from collections.abc import Sequence

from app.config import load_env
from app.models.db import connect, create_tables
from app.services import cache
from app.services.audience import AudienceReport, index_audience
from app.services.ingest import select_creators
from app.services.llm import client_for
from app.services.orgs import get_org_by_slug, slugify
from app.services.vectors import comments_collection
from app.services.youtube import YouTubeClient
from scripts.seed_org import DEMO_ORG_NAME


def _line(r: AudienceReport) -> str:
    if r.error:
        return f"{r.creator}: FAILED: {r.error}"
    result = "estimated" if r.estimated else "no comments, no estimate"
    return f"{r.creator}: videos {r.videos}, comments {r.comments}, {result}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive)")
    parser.add_argument("--roster", action="store_true", help="every roster creator")
    parser.add_argument("--watchlist", action="store_true", help="every watchlist creator")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="refetch the comments")
    args = parser.parse_args(argv)
    names: list[str] = args.names

    load_env()
    cache.reset_stats()
    key = os.environ.get("YOUTUBE_API_KEY") or None
    if key is None:
        print("YOUTUBE_API_KEY is not set")
        return 1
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
        reports = index_audience(
            conn,
            creators,
            YouTubeClient(key, refresh=args.refresh),
            collection=comments_collection(),
            client=client_for("fast"),
        )
    finally:
        conn.close()
    for report in reports:
        print(_line(report))
    print(f"cache hits {cache.stats.hits}, misses {cache.stats.misses}")
    return 1 if any(r.error for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
