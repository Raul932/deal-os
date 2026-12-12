"""Import the brand contacts from the Claude-in-Chrome export
(data/imports/chrome/contacts/brands.json) for one organization (#114). Each contact stays
`unverified` until a rep changes it; a re-import never changes a status. Rows from LinkedIn or
without a source page are skipped and printed. Exits 1 for an unknown organization.

Run from backend/:
  uv run python -m scripts.import_contacts [--org SLUG]
"""

import argparse
import sys
from collections.abc import Sequence

from app.config import load_env
from app.models.db import connect, create_tables
from app.services.brand_contacts import contacts_file, import_contacts_file
from app.services.orgs import get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    args = parser.parse_args(argv)

    load_env()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 1
        warnings: list[str] = []
        count = import_contacts_file(conn, org.id, warnings)
    finally:
        conn.close()
    print(f"{contacts_file()}: contacts imported: {count}")
    for warning in warnings:
        print(f"  skipped: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
