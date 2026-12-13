"""Write each creator's content profile (what they make, for whom, in what tone) from their
stored posts (#131). Indexing writes it for new creators; run this for the ones indexed before.
Needs GEMINI_API_KEY (one fast-tier call per creator with posts, cached). The fast tier shares
its daily quota (20 requests per model on the free tier) with brief parsing: the script makes
at most --max-calls calls (default 10), stops at the first 429, lists the creators left and
exits 1; run it again later, it skips the creators that already have a profile.

Run from backend/:
  uv run python -m scripts.content_profiles                  (every creator of the org)
  uv run python -m scripts.content_profiles Selly "Theo Zeciu" [--org SLUG] [--refresh]
  uv run python -m scripts.content_profiles --max-calls 5
"""

import argparse
import io
import sqlite3
import sys
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.content_profile import PROFILE_CALLS_PER_RUN, ProfileBudget, build_content_profile
from app.services.ingest import select_creators
from app.services.llm import LlmQuotaError, ModelClient
from app.services.orgs import get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME


def _all_creators(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM creators WHERE org_id = ? ORDER BY name COLLATE NOCASE, id", (org_id,)
    ).fetchall()


def main(argv: Sequence[str] | None = None, *, client: ModelClient | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("names", nargs="*", help="creator names (case-insensitive); none = all")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--refresh", action="store_true", help="ask the model again")
    parser.add_argument(
        "--max-calls",
        type=int,
        default=PROFILE_CALLS_PER_RUN,
        help="most model calls in this run (the rest waits for the next run)",
    )
    args = parser.parse_args(argv)
    names: list[str] = args.names

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # names and profiles may quote Romanian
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
        budget = ProfileBudget(cap=args.max_calls)
        todo: list[sqlite3.Row] = []
        for row in creators:
            if args.refresh or not row["content_profile"]:
                todo.append(row)
            else:
                print(f"{row['name']}: has a profile already (--refresh asks again)")
        left: list[sqlite3.Row] = []
        for position, row in enumerate(todo):
            if not budget.open:
                left = todo[position:]
                break
            budget.spend()
            try:
                summary = build_content_profile(
                    conn, row["id"], client=client, refresh=args.refresh
                )
            except LlmQuotaError as error:
                conn.rollback()
                budget.stop()
                print(f"{row['name']}: stopped: {error}")
                left = todo[position:]
                break
            except Exception as error:  # one bad creator must not stop the run
                conn.rollback()
                failed += 1
                print(f"{row['name']}: failed: {type(error).__name__}: {error}")
                continue
            if summary is None:
                print(f"{row['name']}: no posts, no profile")
                continue
            print(f"{row['name']}: {summary[:100]}")
        if left:
            why = "the model's quota is used up" if budget.quota_out else "call cap reached"
            left_names = ", ".join(r["name"] for r in left)
            print(f"stopped ({why}): {len(left)} creators left: {left_names}. Run again later.")
            failed += 1
    finally:
        conn.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
