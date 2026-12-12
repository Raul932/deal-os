"""Run Layer 3 over creators' TikTok posts: download each MP4 once, make its 3x3 contact sheet
and 9 evidence frames, ask Gemini Flash what brands and risks it sees, and update the
brand_exposures ledger. Prints every sighting with its frame for the hand check.

Needs ffmpeg and ffprobe on PATH (winget install Gyan.FFmpeg) for posts with no sheet yet.
A post that already has its sheet needs neither the MP4 nor ffmpeg.

Run from backend/:
  uv run python -m scripts.contact_sheets                (every creator of the demo org)
  uv run python -m scripts.contact_sheets Selly "Erika Isac" [--org SLUG] [--refresh]
Exits 1 when any creator or post failed, so a pnpm or CI step does not read it as a success.
"""

import argparse
import io
import sys
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.contact_sheet import tile_label
from app.services.detection import (
    VISUAL_OVERRIDES_PATH,
    load_brand_terms,
    load_visual_overrides,
    org_brands,
)
from app.services.ingest import select_creators
from app.services.ledger import VisualReport, detect_visual_creator
from app.services.orgs import get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME


def _print_reports(reports: Sequence[VisualReport]) -> None:
    for r in reports:
        print(
            f"{r.creator}: scanned {r.scanned}, sheets {r.sheets},"
            f" written {r.written}, removed {r.removed}"
        )
    print("\nVISUAL")
    for r in reports:
        for v in r.rows:
            print(
                f"  {v.creator} | {v.brand} | {v.exposure_type} | {v.confidence:.2f}"
                f" | {v.posted_at[:10]} | {tile_label(v.timestamp_sec)} | {v.frame} | {v.url}"
                f" | {v.matched_text}"
            )
    print("\nUNKNOWN BRANDS")
    for r in reports:
        for url, brand in r.unknown:
            print(f"  {r.creator} | {brand} | {url}")
    print("\nFAILED")
    for r in reports:
        if r.error:
            print(f"  {r.creator} | whole creator | {r.error}")
        for url, reason in r.failed:
            print(f"  {r.creator} | {url} | {reason}")
    print(
        f"\nWrong brand? Add a drop or rename line to seed/{VISUAL_OVERRIDES_PATH.name}"
        " and run again."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive); none = all")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="ask the model again")
    args = parser.parse_args(argv)
    names: list[str] = args.names
    refresh: bool = args.refresh

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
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
            creators = select_creators(conn, org.id, names, roster=not names, watchlist=not names)
        except ValueError as error:
            print(error)
            return 2
        brands = org_brands(conn, org.id, load_brand_terms())
        overrides = load_visual_overrides()
        reports: list[VisualReport] = []
        for row in creators:
            try:
                report = detect_visual_creator(
                    conn, org.id, row["id"], brands=brands, overrides=overrides, refresh=refresh
                )
            except Exception as error:  # one bad creator must not stop the run
                conn.rollback()
                report = VisualReport(creator=row["name"], error=f"{type(error).__name__}: {error}")
            print(
                f"{report.creator}: {'error' if report.error else 'done'}",
                file=sys.stderr,
                flush=True,
            )
            reports.append(report)
    finally:
        conn.close()
    _print_reports(reports)
    return 1 if any(r.error or r.failed for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
