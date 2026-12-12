"""Run a Market Radar scan for one organization and print its campaigns, with every evidence
post's URL for a hand check, then its opportunities. The angle summary calls Gemini Flash
(cached under data/cache/). Read-only by default: the org's stored radar feed is not touched,
so a hand check with another window cannot replace what the API serves. `--save` stores the
result as the feed. Exits 1 for an unknown organization or an LLM error.

Run from backend/:
  uv run python -m scripts.cluster_campaigns [--org SLUG] [--window-days 180] [--save]
"""

import argparse
from collections.abc import Sequence
from datetime import date

from app.config import load_env, load_pricing
from app.graphs.radar import scan_state
from app.models.db import connect, create_tables
from app.services.creators import local_day
from app.services.llm import LlmError, client_for
from app.services.orgs import get_org_by_slug, slugify
from app.services.radar import CampaignDraft, OpportunityDraft, campaign_evidence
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
    parser.add_argument(
        "--save", action="store_true", help="store the result as the org's radar feed"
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
            state = scan_state(org.id, today(), client_for("fast"), cfg, save=args.save)
        except LlmError as error:
            print(f"scan failed: {error}")
            return 1
        counts = state["counts"]
        mode = "saved as the radar feed" if args.save else "dry run, feed not changed"
        print(
            f"{org.name}, window {cfg.campaign_window_days} days ({mode}): exposures scanned"
            f" {counts.exposures_scanned}, campaigns {counts.campaigns},"
            f" opportunities {counts.opportunities}"
        )
        drafts: list[CampaignDraft] = state["drafts"]
        for c in drafts:
            print(
                f"\n{c.brand} · {c.category} · {c.first_seen} → {c.last_seen}"
                f" · {len(c.creators)} creators · {c.total_views:,} views"
                f" · est. €{c.est_spend_eur:,.2f} (estimate)"
            )
            print(f"  angle: {c.angle_summary or '(none)'}")
            if c.key_messages:
                print(f"  key messages: {', '.join(c.key_messages)}")
            for e in campaign_evidence(conn, org.id, c.exposure_ids, "/"):
                day = local_day(e.posted_at.isoformat())
                print(f"  - {e.creator_name} · {e.platform} · {day} · {e.post_url}")
        found: list[OpportunityDraft] = state["opportunities"]
        if found:
            print("\nOpportunities:")
        for o in found:
            campaign = drafts[o.campaign_index]
            state_text = "active" if o.is_active else "inactive"
            partner = (
                f" · WARNING: {campaign.brand} is an ecosystem partner"
                if o.campaign_brand_is_partner
                else ""
            )
            print(
                f"  {o.score:.4f} · {o.brand} ({o.budget_tier}) vs {campaign.brand}"
                f" campaign · {state_text}{partner}"
            )
            print(f"    {o.why_now}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
