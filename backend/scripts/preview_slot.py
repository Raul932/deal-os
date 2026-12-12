"""Make a slot's concept preview on the real database and print how long it took (AC-07).

Run from backend/ (the backend need not be running):
  uv run python -m scripts.preview_slot --slot 7 --brand Pepsi --variant hero [--org SLUG]

The second run for the same slot, brand and variant prints `cached=True`.
"""

import argparse
import io
import logging
import sys
from collections.abc import Sequence
from typing import TextIO

from app.config import load_env
from app.models.db import connect, create_tables
from app.services import previews
from app.services.cache import CacheMissError
from app.services.images import ImageClient, image_client
from app.services.llm import LlmError
from app.services.orgs import get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME

# The address `pnpm dev` serves: the printed URL opens there.
APP_URL = "http://localhost:8000/"


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def main(argv: Sequence[str] | None = None, *, client: ImageClient | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--slot", type=int, required=True, help="the slot ID")
    parser.add_argument("--brand", required=True, help="the brand; needs data/packshots/<slug>.png")
    parser.add_argument("--variant", choices=("subtle", "hero"), default="hero")
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    args = parser.parse_args(argv)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # brand names may hold Romanian letters

    load_env()
    lines = _Lines()
    logger = logging.getLogger(previews.__name__)
    logger.addHandler(lines)
    level = logger.level
    logger.setLevel(logging.INFO)
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 1
        try:
            preview = previews.generate_preview(
                conn,
                org.id,
                args.slot,
                args.brand,
                args.variant,
                APP_URL,
                client or image_client(),
            )
        except previews.PreviewError as error:
            print(f"error {error.status}: {error}")
            return 1
        except (LlmError, CacheMissError) as error:
            print(f"image model: {error}")
            return 1
        for line in lines.lines:
            print(line)
        print(preview.image_url)
        return 0
    finally:
        conn.close()
        logger.removeHandler(lines)
        logger.setLevel(level)


if __name__ == "__main__":
    raise SystemExit(main())
