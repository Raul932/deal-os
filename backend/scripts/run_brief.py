"""Run a brief end to end through the app, on the real database: parse it, run the inbound
graph, read the saved offer back and recompute every price and the total.

Run from backend/:
  uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt [--org SLUG]
"""

import argparse
import io
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from fastapi.testclient import TestClient

from app.config import load_env
from app.main import app
from app.models.db import connect, create_tables
from app.models.schemas import Offer, RunEvent
from app.services.orgs import get_org_by_slug, slugify
from app.services.pricing import creator_price, offer_total, tier2_cap
from scripts.seed_org import DEMO_ORG_NAME

# The address `pnpm dev` serves. The offer stores evidence-frame URLs under the request's
# base URL, so the Deal Room can load the frames of an offer this script saves.
APP_URL = "http://localhost:8000"


def app_client() -> TestClient:
    return TestClient(app, base_url=APP_URL)


def sse_events(body: str) -> list[RunEvent]:
    """One `data:` line per event block."""
    events: list[RunEvent] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data:"):
                events.append(RunEvent.model_validate_json(line.removeprefix("data:").strip()))
    return events


def recompute(offer: Offer) -> str:
    """`OK`, or the first figure that does not recompute from its raw inputs."""
    for c in [*offer.tier1.creators, *offer.excluded]:
        price = creator_price(c.median_views_10, c.cpm_eur)
        if price != c.price_eur:
            return f"MISMATCH {c.name}: {c.median_views_10} views × €{c.cpm_eur} → €{price}"
    total = offer_total(c.price_eur for c in offer.tier1.creators if c.included)
    if total != offer.tier1.total_eur:
        return f"MISMATCH total: €{total} recomputed, €{offer.tier1.total_eur} sent"
    tier2 = offer.tier2
    total2 = offer_total(
        [
            offer.tier1.total_eur,
            *(s.value_eur for s in tier2.slots),
            *(a.price_eur for a in tier2.internal_assets),
        ]
    )
    if total2 != tier2.total_eur:
        return f"MISMATCH tier2 total: €{total2} recomputed, €{tier2.total_eur} sent"
    cap = tier2_cap(offer.parsed_brief.budget_eur or 0)
    if tier2.total_eur > cap:
        return f"OVER CAP tier2: €{tier2.total_eur} over the €{cap} cap"
    return "OK"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("brief", type=Path, help="a text file with the brief")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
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
    finally:
        conn.close()
    if org is None:
        print(f"unknown organization: {args.org} (run scripts.seed_org first)")
        return 2
    headers = {"X-Org-Id": str(org.id)}
    text = args.brief.read_text(encoding="utf-8")

    with app_client() as client:
        started = time.perf_counter()
        r = client.post("/api/briefs/parse", headers=headers, data={"text": text})
        parse_seconds = time.perf_counter() - started
        if r.status_code != 200:
            print(f"parse failed: {r.status_code} {r.text}")
            return 1
        brief: dict[str, Any] = r.json()
        print("PARSED")
        print(f"  {json.dumps(brief, ensure_ascii=False)}")

        r = client.post("/api/briefs/run", headers=headers, json={"brief": brief})
        seconds = time.perf_counter() - started
        events = sse_events(r.text)
        print("\nEVENTS")
        for e in events:
            suffix = f" | offer {e.result_id}" if e.result_id is not None else ""
            print(f"  {e.step} | {e.status} | {e.detail}{suffix}")
        offer_id = events[-1].result_id if events else None
        if offer_id is None:
            print("\nthe run ended without an offer")
            return 1
        r = client.get(f"/api/offers/{offer_id}", headers=headers)
        offer = Offer.model_validate(r.json())

    print(
        f"\nOFFER {offer.id} | {offer.brand} | {offer.category} | competitors: "
        f"{', '.join(offer.competitors) or '(none)'} | cooldown {offer.cooldown_days} days"
    )
    print("\nTIER 1")
    for c in offer.tier1.creators:
        mark = "in " if c.included else "out"
        print(
            f"  [{mark}] {c.name} | score {c.match_score:.4f} | {c.median_views_10:,} views"
            f" | CPM €{c.cpm_eur:,.2f} | €{c.price_eur:,.2f} | {c.severity}"
        )
    budget = offer.parsed_brief.budget_eur or 0
    print(f"  total: €{offer.tier1.total_eur:,.2f} of €{budget:,.2f}")
    print("\nTIER 2")
    for s in offer.tier2.slots:
        print(
            f"  {s.production_title} · scene {s.scene_number} · {s.category} · €{s.value_eur:,.2f}"
        )
    for a in offer.tier2.internal_assets:
        print(f"  {a.name} · €{a.price_eur:,.2f}")
    print(f"  total: €{offer.tier2.total_eur:,.2f} of €{tier2_cap(budget):,.2f}")
    print("\nEXCLUDED")
    for c in offer.excluded:
        first = c.findings[0] if c.findings else None
        url = first.exposure.evidence_url if first and first.exposure else ""
        reason = first.reason if first else ""
        print(f"  {c.name} | {c.severity} | {reason} | {url}")
    # AC-03 times the whole path, brief text to saved offer: parse plus the graph.
    print(f"\nrun: {seconds:.1f} s (parse {parse_seconds:.1f} s)")
    print(f"recompute: {recompute(offer)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
