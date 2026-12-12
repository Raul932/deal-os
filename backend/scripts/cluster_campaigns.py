"""Run a Market Radar scan for one organization and print its campaigns, with every evidence
post's URL for a hand check, then its opportunities. The angle summary calls Gemini Flash
(cached under data/cache/). Exits 1 for an unknown organization or an LLM error.

Run from backend/:
  uv run python -m scripts.cluster_campaigns [--org SLUG] [--window-days 180]
"""

import argparse
from collections.abc import Sequence
from datetime import date

from app.config import load_env, load_pricing
from app.graphs.radar import run_scan
from app.models.db import connect, create_tables
from app.services.creators import local_day
from app.services.llm import LlmError, client_for
from app.services.orgs import get_org_by_slug, slugify
from app.services.radar import list_campaigns, list_opportunities
from scripts.seed_org import DEMO_ORG_NAME


def today() -> date:
    """The scan's day. Tests replace it."""
    return date.today()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument(
        "--window-days", type=int, help="campaign window in days (default: pricing.yaml)"
    )
    args = parser.parse_args(argv)

    load_env()
    cfg = load_pricing()
    if args.window_days is not None:
        cfg = cfg.model_copy(update={"campaign_window_days": args.window_days})
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 1
        try:
            counts = run_scan(org.id, today(), client_for("fast"), cfg)
        except LlmError as error:
            print(f"scan failed: {error}")
            return 1
        print(
            f"{org.name}, window {cfg.campaign_window_days} days: exposures scanned"
            f" {counts.exposures_scanned}, campaigns {counts.campaigns},"
            f" opportunities {counts.opportunities}"
        )
        for c in list_campaigns(conn, org.id, "/"):
            print(
                f"\n#{c.id} {c.brand} · {c.category} · {c.first_seen} → {c.last_seen}"
                f" · {len(c.creators)} creators · {c.total_views:,} views"
                f" · est. €{c.est_spend_eur:,.2f} (estimate)"
            )
            print(f"  angle: {c.angle_summary or '(none)'}")
            if c.key_messages:
                print(f"  key messages: {', '.join(c.key_messages)}")
            for e in c.evidence:
                day = local_day(e.posted_at.isoformat())
                print(f"  - {e.creator_name} · {e.platform} · {day} · {e.post_url}")
        opportunities = list_opportunities(conn, org.id)
        if opportunities:
            print("\nOpportunities:")
        for o in opportunities:
            state = "active" if o.is_active else "inactive"
            partner = (
                f" · WARNING: {o.campaign_brand} is an ecosystem partner"
                if o.campaign_brand_is_partner
                else ""
            )
            print(
                f"  {o.score:.4f} · {o.brand} ({o.budget_tier}) vs {o.campaign_brand}"
                f" campaign #{o.campaign_id} · {state}{partner}"
            )
            print(f"    {o.why_now}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
