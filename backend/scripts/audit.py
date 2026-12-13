"""Audit the org's creators for one brand: severity with evidence, the match ranking and Tier 1.
Reads the ledger only: no LLM and no API calls.

Run from backend/:
  uv run python -m scripts.audit Pepsi --budget 40000 --exclude alcohol
  uv run python -m scripts.audit Glovo --budget 60000 --exclude alcohol gambling [--org SLUG]
"""

import argparse
import io
import sys
from collections.abc import Sequence
from datetime import date
from typing import TextIO

from app.config import load_env
from app.graphs.inbound import (
    asking_brand,
    audit_exposures,
    expand_competitors,
    match_creators,
    select_tier1,
)
from app.models.db import connect, create_tables
from app.models.schemas import ParsedBrief
from app.services.orgs import find_sponsor, get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("brand", help="the asking brand, as in the catalog")
    parser.add_argument("--budget", type=float, default=40_000, help="budget in euros")
    parser.add_argument("--exclude", nargs="*", default=[], help="exclusion tags, e.g. alcohol")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    args = parser.parse_args(argv)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        # Creator names hold Romanian letters; a Windows console defaults to cp1252.
        stdout.reconfigure(encoding="utf-8")
    load_env()
    today = date.today()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 2
        brief = ParsedBrief(
            brand=args.brand,
            budget_eur=args.budget,
            target_age_bands=[],
            target_countries=[],
            objectives=[],
            mandatory_messages=[],
            exclusions=list(args.exclude),
        )
        in_catalog = find_sponsor(conn, org.id, args.brand) is not None
        expansion = expand_competitors(conn, org.id, brief.brand)
        asking = asking_brand(conn, org.id, brief, expansion)
        match = match_creators(conn, org.id, brief.exclusions, today)
        audits = audit_exposures(
            conn, org.id, [c.creator_id for c in match.candidates], asking, today, ""
        )
        tier1 = select_tier1(match.candidates, audits, args.budget)
    finally:
        conn.close()

    known = "catalog" if in_catalog else "not in the catalog: suggested by the model"
    print(f"{asking.brand} ({known}) | today {today} | cooldown {asking.cooldown_days} days")
    print(f"competitors: {', '.join(asking.competitors) or '(none)'}")
    print(f"exclusions: {', '.join(asking.exclusions) or '(none)'}")

    print("\nSEVERITY")
    for c in match.candidates:
        audit = audits[c.creator_id]
        print(f"  {c.name}: {audit.severity}")
        for f in audit.findings:
            url = f.exposure.evidence_url if f.exposure else ""
            print(f"    {f.severity} | {f.reason} | {url}")

    print("\nEXCLUDED")
    for e in match.excluded:
        print(f"  {e.name} | {e.exclusion} | exposure {e.exposure_id}")

    print("\nRANKING")
    priced = {p.candidate.creator_id: p for p in tier1.picked + tier1.blocked + tier1.benched}
    for i, c in enumerate(match.candidates, 1):
        print(f"  {i}. {c.name} | {c.match_score:.4f} | €{priced[c.creator_id].price_eur:,.2f}")

    print(f"\nTIER 1 (budget €{args.budget:,.2f})")
    for label, items in (
        ("picked", tier1.picked),
        ("blocked", tier1.blocked),
        ("benched", tier1.benched),
    ):
        names = ", ".join(
            f"{p.candidate.name} €{p.price_eur:,.2f}"
            + (f" ({p.bench_reason})" if p.bench_reason else "")
            for p in items
        )
        print(f"  {label}: {names or '(none)'}")
    print(f"  total: €{tier1.total_eur:,.2f}")
    print(f"  not indexed: {len(match.not_indexed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
