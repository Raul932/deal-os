"""Run Layer 1 over creators' stored posts and update the brand_exposures ledger. Makes no API
calls except TikTok cover downloads, so run it right after ingest, while cover URLs are fresh.

Run from backend/:
  uv run python -m scripts.detect                 (every creator of the demo org)
  uv run python -m scripts.detect Selly "Erika Isac" [--org SLUG]
"""

import argparse
import io
import sys
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.detection import load_brand_terms, load_disclosure_terms, org_brands
from app.services.ingest import select_creators
from app.services.ledger import DetectReport, detect_creator
from app.services.orgs import get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME


def _print_reports(reports: Sequence[DetectReport]) -> None:
    for r in reports:
        print(f"{r.creator}: scanned {r.scanned}, written {r.written}, removed {r.removed}")
    print("\nPAID")
    for r in reports:
        for p in r.paid:
            cover = "" if p.platform != "tiktok" else f" | cover {'ok' if p.cover else 'missing'}"
            print(
                f"  {p.creator} | {p.brand} | {p.platform} | {p.posted_at[:10]} | {p.url}"
                f" | {p.matched_text}{cover}"
            )
    print("\nSPONSORED, BRAND UNKNOWN")
    for r in reports:
        for url in r.brand_unknown:
            print(f"  {r.creator} | {url}")
    print("\nNO POST DATE")
    for r in reports:
        for url in r.undated:
            print(f"  {r.creator} | {url}")
    for r in reports:
        if r.covers_missing:
            print(f"\ncover missing: rerun ingest --refresh for {r.creator}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive); none = all")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    args = parser.parse_args(argv)
    names: list[str] = args.names

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        # Captions hold emoji and Romanian letters; a Windows console defaults to cp1252.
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
        disclosures = load_disclosure_terms()
        reports = [
            detect_creator(conn, org.id, row["id"], brands=brands, disclosures=disclosures)
            for row in creators
        ]
    finally:
        conn.close()
    _print_reports(reports)
    return 0


if __name__ == "__main__":
    sys.exit(main())
