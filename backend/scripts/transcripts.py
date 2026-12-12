"""Get transcripts of creators' YouTube videos, store them as 30-second chunks in ChromaDB, and
write spoken brand mentions to the ledger (Layer 2). Run it after scripts.ingest, from the
laptop: YouTube blocks transcripts from cloud IPs. Needs GEMINI_API_KEY, and GROQ_API_KEY for
demo creators' videos without captions.

Run from backend/:
  uv run python -m scripts.transcripts                  (every creator with YouTube videos)
  uv run python -m scripts.transcripts Selly "Theo Zeciu" [--org SLUG] [--refresh] [--peek N]
"""

import argparse
import io
import sqlite3
import sys
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.detection import load_brand_terms, org_brands
from app.services.ingest import select_creators
from app.services.ledger import AudioDeps, AudioReport, default_audio_deps, detect_audio_creator
from app.services.orgs import get_org_by_slug, slugify
from app.services.transcripts import load_demo_creators
from scripts.seed_org import DEMO_ORG_NAME


def _creators_with_videos(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM creators c WHERE c.org_id = ? AND EXISTS (SELECT 1 FROM content_items i"
        " WHERE i.creator_id = c.id AND i.platform = 'youtube') ORDER BY c.id",
        (org_id,),
    ).fetchall()


def _print_reports(reports: Sequence[AudioReport]) -> None:
    for r in reports:
        print(
            f"{r.creator}: videos {r.videos}, captions {r.captions}, whisper {r.whisper},"
            f" no captions {r.no_captions}, blocked {r.blocked},"
            f" errors {r.errors}, chunks {r.chunks},"
            f" pieces sent {r.candidates}, written {r.written}, removed {r.removed},"
            f" dropped {r.dropped}"
        )
        for note in r.notes:
            print(f"  {note}")
    print("\nMENTIONS")
    for r in reports:
        for m in r.mentions:
            print(
                f"  {m.creator} | {m.brand} | {m.exposure_type} | t={m.timestamp_sec}s"
                f" | {m.quote} | {m.url}"
            )


def _peek(deps: AudioDeps, creators: Sequence[sqlite3.Row], n: int) -> None:
    if deps.collection is None:
        return
    print("\nPEEK")
    for row in creators:
        got = deps.collection.get(where={"creator_id": row["id"]}, limit=n)
        for meta, doc in zip(got["metadatas"] or [], got["documents"] or [], strict=True):
            print(
                f"  {row['name']} | {meta.get('video_id')} | start {meta.get('start_sec')}s"
                f" | {meta.get('language')} | {doc[:80]}"
            )


def main(argv: Sequence[str] | None = None, *, deps: AudioDeps | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive); none = all")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="fetch transcripts again")
    parser.add_argument("--peek", type=int, default=0, help="show N stored chunks per creator")
    args = parser.parse_args(argv)
    names: list[str] = args.names

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        # Transcripts hold Romanian letters; a Windows console defaults to cp1252.
        stdout.reconfigure(encoding="utf-8")
    load_env()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 2
        try:
            creators = (
                select_creators(conn, org.id, names)
                if names
                else _creators_with_videos(conn, org.id)
            )
        except ValueError as error:
            print(error)
            return 2
        audio = deps or default_audio_deps()
        brands = org_brands(conn, org.id, load_brand_terms())
        demo = load_demo_creators()
        reports: list[AudioReport] = []
        for row in creators:
            try:
                reports.append(
                    detect_audio_creator(
                        conn,
                        org.id,
                        row["id"],
                        audio,
                        brands=brands,
                        demo=demo,
                        refresh=args.refresh,
                    )
                )
            except Exception as error:  # one bad creator must not stop the run
                conn.rollback()
                failed = AudioReport(creator=row["name"], errors=1)
                failed.notes.append(f"creator failed: {type(error).__name__}: {error}")
                reports.append(failed)
    finally:
        conn.close()
    _print_reports(reports)
    if args.peek > 0:
        _peek(audio, creators, args.peek)
    return 1 if any(r.blocked or r.errors for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
