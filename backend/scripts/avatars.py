"""Store a profile picture for each creator of an organization (#207): the YouTube channel's
avatar, else the TikTok profile's, saved under data/media/avatars/. A creator whose picture is
already on disk is skipped unless --refresh. Prints one line per creator and a summary; a
creator with no reachable picture keeps showing initials in the app.

Run from backend/ (on a copy of the data: DATA_DIR=<folder> before the command):
  uv run python -m scripts.avatars [--org SLUG] [--refresh]
  uv run python -m scripts.avatars --creator 7 [--refresh]
  uv run python -m scripts.avatars --creator 7 --file path/to/picture.jpg
"""

import argparse
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx2

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.avatars import ensure_picture, save_picture
from app.services.orgs import get_org_by_slug, slugify
from app.services.youtube import YouTubeClient
from scripts.seed_org import DEMO_ORG_NAME


def clients(refresh: bool) -> tuple[YouTubeClient | None, str | None, httpx2.Client | None]:
    """The YouTube client, the Apify token and the HTTP client for downloads (`None`: one per
    download). Replaced in tests."""
    key = os.environ.get("YOUTUBE_API_KEY") or None
    youtube = YouTubeClient(key, refresh=refresh) if key else None
    return youtube, os.environ.get("APIFY_TOKEN") or None, None


def _creators(conn: sqlite3.Connection, org_id: int, creator_id: int | None) -> list[sqlite3.Row]:
    if creator_id is not None:
        return conn.execute(
            "SELECT * FROM creators WHERE org_id = ? AND id = ?", (org_id, creator_id)
        ).fetchall()
    return conn.execute("SELECT * FROM creators WHERE org_id = ? ORDER BY id", (org_id,)).fetchall()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--creator", type=int, help="one creator, by ID")
    parser.add_argument("--file", type=Path, help="a picture file for --creator, stored as is")
    parser.add_argument("--refresh", action="store_true", help="fetch again pictures on disk")
    args = parser.parse_args(argv)
    creator_id: int | None = args.creator
    file: Path | None = args.file
    if file is not None and creator_id is None:
        parser.error("--file needs --creator")

    load_env()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 1
        creators = _creators(conn, org.id, creator_id)
        if not creators:
            print(f"no creator {creator_id} in {args.org}" if creator_id else "no creators")
            return 1
        if file is not None:
            [creator] = creators
            stored = save_picture(conn, creator["id"], file)
            print(f"{creator['name']}: {'picture saved' if stored else f'no file at {file}'}")
            return 0 if stored else 1
        youtube, token, http = clients(args.refresh)
        saved = 0
        for creator in creators:
            try:
                stored = ensure_picture(conn, creator, youtube, token, http, refresh=args.refresh)
            except Exception as error:  # noqa: BLE001 - one creator never stops the others
                print(f"{creator['name']}: no picture found ({error or type(error).__name__})")
                continue
            if stored:
                saved += 1
                print(f"{creator['name']}: picture saved")
            else:
                print(f"{creator['name']}: no picture found")
        print(f"{saved} of {len(creators)} creators have a picture")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
