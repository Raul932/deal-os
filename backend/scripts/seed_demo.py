"""Build the demo data set (#193) through the app's own API, in-process, on whatever database
`DATA_DIR` points at: six productions (two films, two YouTube shows, two music videos), their
safe slots approved and published, deals run from real briefs that reserve and sell slots,
more events and catalog tracks, and a picture on every Vault card. Every slot, score, price
and deal comes from the real pipeline; only the scripts in `seed/demo/` and its events are
invented. Safe to run again: whatever exists is left as it is.

Run from backend/:
  uv run python -m scripts.seed_demo [--org SLUG] [--clean-copies] [--reanalyze] [--skip-deals]

  --clean-copies  delete the test copies of "Weekend la mare" (keeps the oldest one); without
                  it the copies are only listed
  --reanalyze     analyze every slate script again, even one that has slots
  --skip-deals    do not run the briefs
"""

import argparse
import io
import json
import shutil
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO, cast, get_args

import yaml
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import TypeAdapter

from app.config import SEED_DIR, data_dir, load_env
from app.models.db import connect, create_tables
from app.models.schemas import (
    CastMemberInput,
    CreatorSummary,
    Entity,
    OfferSummary,
    OwnAsset,
    ProductionAnalysis,
    ProductionSummary,
    ProductionType,
    TrackCandidate,
    VaultOverview,
    VaultSlot,
)
from app.services.orgs import fold, get_org_by_slug, slugify
from app.services.vault_images import holder
from scripts.run_brief import app_client, sse_events
from scripts.seed_org import DEMO_ORG_NAME

DEMO_DIR = SEED_DIR / "demo"
BRIEFS_DIR = Path(__file__).parent / "briefs"
KEPT_TITLE = "Weekend la mare"

APPROVE_MIN_FIT = 5
TRACKS = 8
TRACKS_PER_ARTIST = 2
TRACK_PRICE_EUR = 8000
IMAGE_PASSES = 5

_PRODUCTIONS = TypeAdapter(list[ProductionSummary])
_CREATORS = TypeAdapter(list[CreatorSummary])
_ENTITIES = TypeAdapter(list[Entity])
_OFFERS = TypeAdapter(list[OfferSummary])
_CANDIDATES = TypeAdapter(list[TrackCandidate])


@dataclass(frozen=True)
class CastEntry:
    character: str | None
    creator: str


@dataclass(frozen=True)
class SlateEntry:
    title: str
    file: Path
    type: ProductionType
    entity: str
    budget_eur: float
    cast: tuple[CastEntry, ...]


@dataclass(frozen=True)
class DealEntry:
    brief: Path
    status: str  # draft, sent or won


def _yaml_list(path: Path) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path.name}: expected a list")
    return cast(list[dict[str, Any]], data)


def load_slate(seed_dir: Path = DEMO_DIR) -> list[SlateEntry]:
    """The productions of `slate.yaml`, script paths resolved under `seed_dir`."""
    entries: list[SlateEntry] = []
    for item in _yaml_list(seed_dir / "slate.yaml"):
        kind = str(item["type"])
        if kind not in get_args(ProductionType):
            raise ValueError(f"{item['title']}: unknown type {kind}")
        entries.append(
            SlateEntry(
                title=str(item["title"]),
                file=seed_dir / str(item["file"]),
                type=cast(ProductionType, kind),
                entity=str(item["entity"]),
                budget_eur=float(item["budget_eur"]),
                cast=tuple(
                    CastEntry(
                        character=str(m["character"]) if m.get("character") else None,
                        creator=str(m["creator"]),
                    )
                    for m in cast(list[dict[str, Any]], item.get("cast") or [])
                ),
            )
        )
    return entries


def load_deals(seed_dir: Path = DEMO_DIR, briefs_dir: Path = BRIEFS_DIR) -> list[DealEntry]:
    return [
        DealEntry(brief=briefs_dir / str(d["brief"]), status=str(d["status"]))
        for d in _yaml_list(seed_dir / "deals.yaml")
    ]


def resolve_cast(entry: SlateEntry, creators_by_name: Mapping[str, int]) -> list[CastMemberInput]:
    """The entry's cast with roster IDs. `creators_by_name` is keyed by folded name.
    `ValueError` naming a creator who is not on the roster."""
    members: list[CastMemberInput] = []
    for member in entry.cast:
        creator_id = creators_by_name.get(fold(member.creator))
        if creator_id is None:
            raise ValueError(f"{entry.title}: {member.creator} is not on the roster")
        members.append(CastMemberInput(creator_id=creator_id, character=member.character))
    return members


def copies_to_delete(productions: Sequence[ProductionSummary]) -> tuple[int | None, list[int]]:
    """The "Weekend la mare" to keep (the lowest ID titled exactly so) and the test copies to
    delete (every other production whose title holds the name)."""
    exact = [p.id for p in productions if p.title == KEPT_TITLE]
    kept = min(exact) if exact else None
    name = fold(KEPT_TITLE)
    copies = sorted(p.id for p in productions if name in fold(p.title) and p.id != kept)
    return kept, copies


def pick_tracks(candidates: Sequence[TrackCandidate], limit: int = TRACKS) -> list[TrackCandidate]:
    """The most viewed candidates, at most `TRACKS_PER_ARTIST` per artist, `limit` in all."""
    ranked = sorted(candidates, key=lambda c: (c.views is None, -(c.views or 0), c.content_item_id))
    per_artist: Counter[str] = Counter()
    picked: list[TrackCandidate] = []
    for candidate in ranked:
        if len(picked) >= limit:
            break
        artist = fold(candidate.artist)
        if per_artist[artist] >= TRACKS_PER_ARTIST:
            continue
        per_artist[artist] += 1
        picked.append(candidate)
    return picked


def brands_without_image(slots: Sequence[VaultSlot]) -> list[str]:
    """The brands a product image would turn a scene still into a preview for: the buyer of a
    held slot showing a still, or the first suggested brand of an available one. Once each."""
    brands: dict[str, str] = {}
    for slot in slots:
        if slot.image_url is None or slot.image_brand is not None:
            continue
        brand = holder(slot)
        if brand is None and slot.suggested_brands:
            brand = slot.suggested_brands[0].brand
        if brand is not None:
            brands.setdefault(fold(brand), brand)
    return list(brands.values())


# --- the run -----------------------------------------------------------------------------


class Seeder:
    def __init__(self, client: TestClient, org_id: int, args: argparse.Namespace) -> None:
        self.client = client
        self.headers = {"X-Org-Id": str(org_id)}
        self.args = args
        self.failures = 0

    def fail(self, line: str) -> None:
        self.failures += 1
        print(f"  FAILED {line}")

    def call(self, method: str, url: str, **kwargs: Any) -> Response | None:
        r = self.client.request(method, url, headers=self.headers, **kwargs)
        if r.status_code >= 300:
            self.fail(f"{method} {url}: {r.status_code} {r.text[:300]}")
            return None
        return r

    def productions(self) -> list[ProductionSummary]:
        r = self.call("GET", "/api/productions")
        return _PRODUCTIONS.validate_json(r.content) if r else []

    def overview(self) -> VaultOverview | None:
        r = self.call("GET", "/api/vault/overview")
        return VaultOverview.model_validate_json(r.content) if r else None

    def analysis(self, production_id: int) -> ProductionAnalysis | None:
        r = self.call("GET", f"/api/productions/{production_id}")
        return ProductionAnalysis.model_validate_json(r.content) if r else None

    # 1. copies
    def copies(self) -> None:
        print("\n1. Test copies of Weekend la mare")
        kept, copies = copies_to_delete(self.productions())
        print(f"  keep {kept}" if kept else "  no exact Weekend la mare to keep")
        if not copies:
            print("  none to delete")
            return
        if not self.args.clean_copies:
            print(f"  would delete {copies} (run with --clean-copies)")
            return
        overview = self.overview()
        if overview is None:
            return
        holders: set[int] = set()
        for slot in overview.slots:
            if slot.production_id not in copies:
                continue
            for deal in slot.deals:
                if deal.hold != "none":
                    holders.add(deal.offer_id)
                    self.call(
                        "POST",
                        f"/api/vault/slots/{slot.id}/release",
                        json={"offer_id": deal.offer_id},
                    )
            self.call("PATCH", f"/api/vault/slots/{slot.id}", json={"published": False})
        for production_id in copies:
            if self.call("DELETE", f"/api/productions/{production_id}"):
                print(f"  deleted production {production_id}")
        for offer_id in sorted(holders):
            if self.call("PATCH", f"/api/offers/{offer_id}", json={"archived": True}):
                print(f"  archived deal {offer_id} (it held a deleted copy's slots)")

    # 2. product images
    def packshots(self) -> None:
        print("\n2. Product images")
        target = data_dir() / "packshots"
        target.mkdir(parents=True, exist_ok=True)
        for source in sorted((DEMO_DIR / "packshots").glob("*.png")):
            if (target / source.name).exists():
                print(f"  exists {source.name}")
            else:
                shutil.copyfile(source, target / source.name)
                print(f"  copied {source.name}")

    # 3. productions
    def slate(self, slate: Sequence[SlateEntry]) -> list[int]:
        print("\n3. Productions")
        r = self.call("GET", "/api/entities")
        entities = {fold(e.name): e.id for e in _ENTITIES.validate_json(r.content)} if r else {}
        r = self.call("GET", "/api/creators", params={"is_roster": "true"})
        creators = {fold(c.name): c.id for c in _CREATORS.validate_json(r.content)} if r else {}
        existing = {p.title: p.id for p in reversed(self.productions())}  # oldest wins
        ids: list[int] = []
        for entry in slate:
            try:
                members = resolve_cast(entry, creators)
            except ValueError as error:
                self.fail(str(error))
                continue
            entity_id = entities.get(fold(entry.entity))
            if entity_id is None:
                self.fail(f"{entry.title}: no entity {entry.entity}")
                continue
            production_id = existing.get(entry.title)
            if production_id is None:
                production_id = self._create(entry, entity_id, members)
                if production_id is None:
                    continue
            else:
                self._update(production_id, entry, entity_id, members)
            analysis = self.analysis(production_id)
            if analysis is None:
                continue
            if analysis.production.run.status != "ready":
                self.fail(
                    f"{entry.title}: analysis {analysis.production.run.status}"
                    f" ({analysis.production.run.error})"
                )
            ids.append(production_id)
        return ids

    def _create(
        self, entry: SlateEntry, entity_id: int, members: list[CastMemberInput]
    ) -> int | None:
        data = {
            "title": entry.title,
            "type": entry.type,
            "budget_eur": str(entry.budget_eur),
            "entity_id": str(entity_id),
            "cast": json.dumps([m.model_dump() for m in members]),
        }
        files = {"file": (entry.file.name, entry.file.read_bytes(), "text/plain")}
        r = self.call("POST", "/api/productions", data=data, files=files)
        if r is None:
            return None
        production_id = int(r.json()["production_id"])
        print(f"  created {entry.title} ({production_id}), analyzed")
        return production_id

    def _update(
        self,
        production_id: int,
        entry: SlateEntry,
        entity_id: int,
        members: list[CastMemberInput],
    ) -> None:
        analysis = self.analysis(production_id)
        if analysis is None:
            return
        production = analysis.production
        patch: dict[str, Any] = {}
        if production.budget_eur != entry.budget_eur:
            patch["budget_eur"] = entry.budget_eur
        if production.entity_id != entity_id:
            patch["entity_id"] = entity_id
        current = sorted((m.creator_id, m.character or "") for m in production.cast)
        if current != sorted((m.creator_id, m.character or "") for m in members):
            patch["cast"] = [m.model_dump() for m in members]
        if patch:
            self.call("PATCH", f"/api/productions/{production_id}", json=patch)
            print(f"  updated {entry.title} ({production_id}): {', '.join(patch)}")
        reran = "cast" in patch
        if not reran and (self.args.reanalyze or not analysis.slots):
            if self.call("POST", f"/api/productions/{production_id}/analyze"):
                print(f"  analyzed {entry.title} ({production_id}) again")
        elif not patch:
            print(f"  exists {entry.title} ({production_id})")

    # 4. review and publish
    def publish(self, production_ids: Sequence[int]) -> None:
        print("\n4. Review and publish")
        for production_id in production_ids:
            analysis = self.analysis(production_id)
            if analysis is None:
                continue
            approved = 0
            for slot in analysis.slots:
                if (
                    slot.status == "draft"
                    and not slot.safety_flag
                    and not slot.is_internal
                    and (slot.fit_score or 0) >= APPROVE_MIN_FIT
                ):
                    if self.call("PATCH", f"/api/slots/{slot.id}", json={"status": "approved"}):
                        approved += 1
            r = self.call("POST", f"/api/productions/{production_id}/publish")
            published = len(r.json()["published_slot_ids"]) if r else 0
            print(f"  {analysis.production.title}: {approved} approved, {published} published")

    # 5. own assets
    def assets(self) -> None:
        print("\n5. Own assets")
        overview = self.overview()
        if overview is None:
            return
        names = {fold(a.name) for a in overview.assets}
        for event in _yaml_list(DEMO_DIR / "assets.yaml"):
            if fold(str(event["name"])) in names:
                print(f"  exists event {event['name']}")
                continue
            body = {"kind": "owned_event", **event}
            if self.call("POST", "/api/own-assets", json=body):
                print(f"  added event {event['name']}")
        tracks = [a for a in overview.assets if a.kind == "music_sync"]
        needed = TRACKS - len(tracks)
        if needed <= 0:
            print(f"  {len(tracks)} tracks: enough")
            return
        r = self.call("GET", "/api/own-assets/track-candidates")
        candidates = _CANDIDATES.validate_json(r.content) if r else []
        for candidate in pick_tracks(candidates, needed):
            body = {
                "kind": "music_sync",
                "name": candidate.title,
                "price_eur": TRACK_PRICE_EUR,
                "content_item_id": candidate.content_item_id,
            }
            r = self.call("POST", "/api/own-assets", json=body)
            if r is None:
                continue
            asset = OwnAsset.model_validate_json(r.content)
            read = self.client.post(f"/api/own-assets/{asset.id}/read", headers=self.headers)
            note = "read" if read.status_code == 200 else f"not read ({read.status_code})"
            print(f"  added track {candidate.artist} · {candidate.title} · {note}")

    # 6. deals
    def deals(self) -> None:
        print("\n6. Deals")
        if self.args.skip_deals:
            print("  skipped (--skip-deals)")
            return
        for entry in load_deals():
            text = entry.brief.read_text(encoding="utf-8")
            r = self.call("POST", "/api/briefs/parse", data={"text": text})
            if r is None:
                continue
            brief = r.json()
            brand = str(brief.get("brand") or "")
            r = self.call("GET", "/api/offers")
            live = _OFFERS.validate_json(r.content) if r else []
            if any(fold(o.brand) == fold(brand) and o.status == entry.status for o in live):
                print(f"  exists {brand} {entry.status}")
                continue
            r = self.call("POST", "/api/briefs/run", json={"brief": brief})
            events = sse_events(r.text) if r else []
            offer_id = events[-1].result_id if events else None
            if offer_id is None:
                self.fail(f"{entry.brief.name}: the run ended without an offer")
                continue
            steps = {"draft": [], "sent": ["sent"], "won": ["sent", "won"]}[entry.status]
            for status in steps:
                self.call("PATCH", f"/api/offers/{offer_id}", json={"status": status})
            print(f"  ran {brand}: offer {offer_id} {entry.status}")

    # 7. pictures
    def pictures(self) -> VaultOverview | None:
        print("\n7. Pictures")
        overview: VaultOverview | None = None
        for attempt in range(1, IMAGE_PASSES + 1):
            overview = self.overview()  # the job runs before the test client returns
            if overview is None:
                return None
            missing = [s for s in overview.slots if s.image_url is None and not s.safety_flag]
            pending = [s for s in overview.slots if s.image_pending]
            print(f"  pass {attempt}: {len(missing)} without a picture, {len(pending)} started")
            if not missing and not pending:
                break
        return overview

    # 8. report
    def report(self, production_ids: Sequence[int], overview: VaultOverview | None) -> None:
        print("\n8. Report")
        for p in self.productions():
            mark = "" if p.id in production_ids else "  (not in the slate)"
            print(f"  {p.title} | {p.type} | {p.status} | {p.slot_count} slots{mark}")
        scores: Counter[int] = Counter()
        for production_id in production_ids:
            analysis = self.analysis(production_id)
            for slot in analysis.slots if analysis else []:
                if slot.fit_score is not None:
                    scores[slot.fit_score] += 1
        print("  fit scores: " + ", ".join(f"{k}: {scores[k]}" for k in sorted(scores)))
        if overview is None:
            return
        totals = overview.totals
        print(
            f"  Vault: {totals.available.count} available, {totals.reserved.count} reserved,"
            f" {totals.sold.count} sold, {totals.in_review.count} in review"
        )
        events = sum(1 for a in overview.assets if a.kind == "owned_event")
        tracks = sum(1 for a in overview.assets if a.kind == "music_sync")
        print(f"  own assets: {events} events, {tracks} tracks")
        for slot in overview.slots:
            picture = (
                f"preview {slot.image_brand}"
                if slot.image_brand
                else ("scene still" if slot.image_url else "NO PICTURE")
            )
            buyer = holder(slot) or "-"
            print(
                f"  slot {slot.id} | {slot.production_title} | scene {slot.scene_number}"
                f" | {slot.category} | {slot.status} | {buyer} | fit {slot.fit_score} | {picture}"
            )
        missing = brands_without_image(overview.slots)
        print("  brands without a product image: " + (", ".join(missing) or "none"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--org", default=slugify(DEMO_ORG_NAME), help="organization slug")
    parser.add_argument("--clean-copies", action="store_true")
    parser.add_argument("--reanalyze", action="store_true")
    parser.add_argument("--skip-deals", action="store_true")
    args = parser.parse_args(argv)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # Romanian titles; a Windows console is cp1252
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
    print(f"Seeding {org.name} in {data_dir()}")
    slate = load_slate()

    with app_client() as client:
        seeder = Seeder(client, org.id, args)
        seeder.copies()
        seeder.packshots()
        production_ids = seeder.slate(slate)
        seeder.publish(production_ids)
        seeder.assets()
        seeder.deals()
        overview = seeder.pictures()
        seeder.report(production_ids, overview)
    print(f"\n{'OK' if seeder.failures == 0 else f'{seeder.failures} step(s) failed'}")
    return 0 if seeder.failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
