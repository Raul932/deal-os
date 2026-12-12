"""Build a counter-campaign end to end through the app, on the real database (AC-09): time the
run, check every creator of the rival campaign is blocked, and recompute every price.

Run from backend/:
  uv run python -m scripts.build_counter [--org SLUG] [--opportunity ID]

With no ID it builds the top opportunity of the radar feed. Exit code 1 on any failure, or when
the run takes 60 s or more.
"""

import argparse
import io
import sqlite3
import sys
import time
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.models.schemas import Campaign, Offer, Opportunity
from app.services.orgs import get_org_by_slug, slugify
from scripts.run_brief import app_client, recompute, sse_events
from scripts.seed_org import DEMO_ORG_NAME

AC09_LIMIT_S = 60.0


def check_blocked(conn: sqlite3.Connection, org_id: int, campaign: Campaign, offer: Offer) -> str:
    """`OK` when every creator of the campaign is out of Tier 1 and is hard-blocked in
    `excluded` with evidence, or is not indexed (never a candidate); else the first failure."""
    tier1 = {c.creator_id for c in offer.tier1.creators}
    excluded = {c.creator_id: c for c in offer.excluded}
    for creator in campaign.creators:
        if creator.creator_id in tier1:
            return f"FAIL {creator.name} is in Tier 1"
        found = excluded.get(creator.creator_id)
        if found is None:
            row = conn.execute(
                "SELECT median_views_10 FROM creators WHERE org_id = ? AND id = ?",
                (org_id, creator.creator_id),
            ).fetchone()
            if row is not None and row["median_views_10"] is not None:
                return f"FAIL {creator.name} is indexed but not excluded"
            continue
        if found.severity != "hard_block":
            return f"FAIL {creator.name} is {found.severity}, not hard_block"
        if not any(f.severity == "hard_block" and f.exposure for f in found.findings):
            return f"FAIL {creator.name} is blocked without evidence"
    return "OK"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--opportunity", type=int, help="opportunity ID (default: the top one)")
    args = parser.parse_args(argv)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        # Creator names hold Romanian letters; a Windows console defaults to cp1252.
        stdout.reconfigure(encoding="utf-8")
    load_env()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 2
        headers = {"X-Org-Id": str(org.id)}

        with app_client() as client:
            opportunities = [
                Opportunity.model_validate(o)
                for o in client.get("/api/radar/opportunities", headers=headers).json()
            ]
            wanted = [
                o for o in opportunities if args.opportunity in (None, o.id)
            ]  # the feed is best score first
            if not wanted:
                which = f"opportunity {args.opportunity}" if args.opportunity else "opportunities"
                print(f"no {which} in the radar feed (run a radar scan first)")
                return 1
            opportunity = wanted[0]
            campaigns = [
                Campaign.model_validate(c)
                for c in client.get("/api/radar/campaigns", headers=headers).json()
            ]
            [campaign] = [c for c in campaigns if c.id == opportunity.campaign_id]
            print(
                f"OPPORTUNITY {opportunity.id} | {opportunity.brand} vs {campaign.brand}"
                f" | score {opportunity.score} | rival creators:"
                f" {', '.join(c.name for c in campaign.creators)}"
            )

            started = time.perf_counter()
            r = client.post(f"/api/radar/opportunities/{opportunity.id}/build", headers=headers)
            seconds = time.perf_counter() - started
            if r.status_code != 200:
                print(f"build failed: {r.status_code} {r.text}")
                return 1
            events = sse_events(r.text)
            print("\nEVENTS")
            for e in events:
                suffix = f" | offer {e.result_id}" if e.result_id is not None else ""
                print(f"  {e.step} | {e.status} | {e.detail}{suffix}")
            offer_id = events[-1].result_id if events else None
            if offer_id is None:
                print("\nthe run ended without an offer")
                return 1
            offer = Offer.model_validate(
                client.get(f"/api/offers/{offer_id}", headers=headers).json()
            )

        print(f"\nduration: {seconds:.1f} s")
        print(f"offer: {offer.id} | source {offer.source} | campaign {offer.source_campaign_id}")
        print(f"tier 1: {', '.join(c.name for c in offer.tier1.creators) or '(none)'}")
        blocked = check_blocked(conn, org.id, campaign, offer)
        prices = recompute(offer)
    finally:
        conn.close()
    print(f"blocked: {blocked}")
    print(f"prices: {prices}")
    if seconds >= AC09_LIMIT_S:
        print(f"FAIL the build took {seconds:.1f} s, the limit is {AC09_LIMIT_S:g} s")
    return 0 if blocked == "OK" and prices == "OK" and seconds < AC09_LIMIT_S else 1


if __name__ == "__main__":
    sys.exit(main())
