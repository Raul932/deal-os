"""Run the first production steps on a real script: split it into scenes, detect the placement
opportunities with each scene's safety verdict, and price every slot. Nothing is saved.

Run from backend/:
  uv run python -m scripts.analyze_script tests/fixtures/scripts/script_a.txt --type film \\
      --cast "ANDA=<creator name>" --cast "TUDOR=<creator name>" [--org SLUG]
"""

import argparse
import io
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO, cast

from app.config import load_env, load_pricing
from app.graphs.production import (
    detect_opportunities,
    load_cast_reach,
    price_opportunities,
    split_scenes,
)
from app.models.db import connect, create_tables
from app.models.schemas import CastMemberInput, ProductionType
from app.services.llm import ModelClient
from app.services.orgs import fold, get_org_by_slug, slugify
from app.services.pricing import cast_reach_factor
from app.services.scenes import ScriptFileError, script_text, split_by_headings
from scripts.seed_org import DEMO_ORG_NAME

PRODUCTION_TYPES = ("film", "youtube_show", "music_video")


def main(argv: Sequence[str] | None = None, *, client: ModelClient | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("script", type=Path, help="a PDF or UTF-8 text file")
    parser.add_argument("--type", choices=PRODUCTION_TYPES, default="film")
    parser.add_argument(
        "--cast", action="append", default=[], help='"CHARACTER=creator name", repeatable'
    )
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    args = parser.parse_args(argv)
    production_type = cast(ProductionType, args.type)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # Romanian text; a Windows console is cp1252
    load_env()
    conn = connect()
    try:
        create_tables(conn)
        org = get_org_by_slug(conn, args.org)
        if org is None:
            print(f"unknown organization: {args.org} (run scripts.seed_org first)")
            return 2
        members: list[CastMemberInput] = []
        for entry in cast(list[str], args.cast):
            character, _, name = entry.partition("=")
            row = next(
                (
                    r
                    for r in conn.execute(
                        "SELECT id, name FROM creators WHERE org_id = ?", (org.id,)
                    )
                    if fold(r["name"]) == fold(name)
                ),
                None,
            )
            if row is None or not character.strip():
                print(f"unknown creator: {name.strip()} (use CHARACTER=creator name)")
                return 2
            members.append(CastMemberInput(creator_id=row["id"], character=character.strip()))
        reach = load_cast_reach(conn, org.id, members)
    finally:
        conn.close()

    try:
        text = script_text(args.script.read_bytes())
    except ScriptFileError as error:
        print(f"cannot read the script: {error.message}")
        return 2

    started = time.perf_counter()
    method = "regex" if split_by_headings(text) else "LLM"
    scenes = split_scenes(text, client=client)
    split_s = time.perf_counter() - started
    print(f"SPLIT: {len(scenes)} scenes ({method}) in {split_s:.1f} s")

    started = time.perf_counter()
    detection = detect_opportunities(scenes, client=client)
    detect_s = time.perf_counter() - started
    print(f"\nSCENES (detection in {detect_s:.1f} s)")
    for scene in detection.scenes:
        verdict = f"UNSAFE: {scene.safety_reason}" if scene.safety_flag else "safe"
        print(f"  scene {scene.scene_number}: {verdict} | {scene.heading}")

    cfg = load_pricing()
    base = cfg.slot_base_eur[production_type]
    priced = price_opportunities(detection.opportunities, production_type, reach)
    print(f"\nSLOTS ({len(priced)})")
    for p in priced:
        o = p.opportunity
        multiplier = cfg.integration_multiplier[o.integration_level]
        factor = cast_reach_factor(p.cast_median_views, cfg)
        flag = f" | FLAGGED: {o.safety_reason}" if o.safety_flag else ""
        print(
            f"  scene {o.scene_number} | {o.category} | {o.integration_level} | "
            f"{o.character or '-'} | fit {o.fit_score}: {o.fit_reason}{flag}"
        )
        for line in o.source_lines:
            print(f"      > {line}")
        views = p.cast_median_views if p.cast_median_views is not None else "no cast views"
        print(
            f"      €{p.value_eur:.2f} = {base:g} × {multiplier} × {factor:.10g}"
            f" (cast views: {views})"
        )
    print(f"\ndropped: {detection.dropped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
