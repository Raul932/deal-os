"""Build each creator's voice profile (a tone summary and up to 10 transcript snippets) from the
transcript chunks in ChromaDB. Run it after scripts.transcripts. Needs GEMINI_API_KEY (one
fast-tier call per creator with transcripts, cached).

Run from backend/:
  uv run python -m scripts.voice_profiles                  (every creator of the org)
  uv run python -m scripts.voice_profiles Selly "Theo Zeciu" [--org SLUG] [--refresh]
"""

import argparse
import io
import sqlite3
import sys
from collections.abc import Sequence
from typing import TextIO

from chromadb import Collection

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.ingest import select_creators
from app.services.llm import ModelClient
from app.services.orgs import get_org_by_slug, slugify
from app.services.vectors import transcripts_collection
from app.services.voice import build_voice_profile
from scripts.seed_org import DEMO_ORG_NAME


def _all_creators(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM creators WHERE org_id = ? ORDER BY name COLLATE NOCASE, id", (org_id,)
    ).fetchall()


def main(
    argv: Sequence[str] | None = None,
    *,
    collection: Collection | None = None,
    client: ModelClient | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive); none = all")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="ask the model again")
    args = parser.parse_args(argv)
    names: list[str] = args.names

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # tone summaries may quote Romanian
    load_env()
    conn = connect()
    failed = 0
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 2
        try:
            creators = (
                select_creators(conn, org.id, names) if names else _all_creators(conn, org.id)
            )
        except ValueError as error:
            print(error)
            return 2
        chunks = collection if collection is not None else transcripts_collection()
        for row in creators:
            try:
                snippets = build_voice_profile(
                    conn, org.id, row["id"], chunks, client=client, refresh=args.refresh
                )
            except Exception as error:  # one bad creator must not stop the run
                conn.rollback()
                failed += 1
                print(f"{row['name']}: failed: {type(error).__name__}: {error}")
                continue
            if not snippets:
                print(f"{row['name']}: no transcripts, no profile")
                continue
            tone = conn.execute(
                "SELECT tone_summary FROM creators WHERE id = ?", (row["id"],)
            ).fetchone()[0]
            print(f"{row['name']}: {len(snippets)} snippets · tone: {tone[:80]}")
    finally:
        conn.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
