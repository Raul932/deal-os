"""Build the demo data set (#193) through the app's own API, in-process, on whatever database
`DATA_DIR` points at: six productions (two films, two YouTube shows, two music videos), their
safe slots approved and published, deals run from real briefs that reserve and sell slots,
more events and catalog tracks, and a picture on every Vault card. Every slot, score, price
and deal comes from the real pipeline; only the scripts in `seed/demo/` and its events are
invented. Safe to run again: whatever exists is left as it is.

Run from backend/:
  uv run python -m scripts.seed_demo [--org SLUG] [--clean-copies [--dry-run]]
      [--reanalyze TITLE ...] [--skip-deals] [--allow-shared-data]

  --clean-copies  delete the known test copies of "Weekend la mare" (exact titles only; keeps
                  the oldest "Weekend la mare"); without it the copies are only listed
  --dry-run       with --clean-copies: list what would be released and deleted, change nothing
  --reanalyze     analyze the production with this title again from its script file (repeat
                  the flag, or pass "all"); a changed script file is only applied this way,
                  and a new analysis makes new slots
  --skip-deals    do not run the briefs
  --allow-shared-data  run although DATA_DIR is unset or is the shared data folder
"""

import argparse
import io
import json
import os
import re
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

from app.config import SEED_DIR, data_dir, load_env, shared_root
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
from app.services.scenes import script_text
from app.services.vault_images import holder
from scripts.run_brief import app_client, sse_events
from scripts.seed_org import DEMO_ORG_NAME

DEMO_DIR = SEED_DIR / "demo"
BRIEFS_DIR = Path(__file__).parent / "briefs"
KEPT_TITLE = "Weekend la mare"
# Titles of the test copies made while the app was built; the app itself makes copies with
# the exact title or "<title> (copy N)". Nothing else is ever deleted.
KNOWN_COPY_TITLES = frozenset({"Weekend la mare (AC-06)", "script aWeekend la mare (#29 check)"})
_COPY_PATTERN = re.compile(r"^Weekend la mare \(copy \d+\)$")
DEAL_ORDER = ("draft", "sent", "won")
DEAL_STATE_FILE = "seed_demo_deals.json"
MAX_RELEASE_PASSES = 5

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
    brand: str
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
        DealEntry(
            brief=briefs_dir / str(d["brief"]), brand=str(d["brand"]), status=str(d["status"])
        )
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
    delete: its exact-title duplicates, "Weekend la mare (copy N)" and the known test titles.
    No exact "Weekend la mare" to keep: nothing is deleted. Other titles, "Weekend la mare 2"
    included, are never touched."""
    exact = [p.id for p in productions if p.title == KEPT_TITLE]
    if not exact:
        return None, []
    kept = min(exact)
    copies = sorted(
        p.id
        for p in productions
        if p.id != kept
        and (p.title == KEPT_TITLE or p.title in KNOWN_COPY_TITLES or _COPY_PATTERN.match(p.title))
    )
    return kept, copies


def oldest_by_title(productions: Sequence[ProductionSummary]) -> dict[str, int]:
    """The canonical production of each title: the oldest (lowest ID), whatever the order the
    list comes in."""
    oldest: dict[str, int] = {}
    for p in productions:
        if p.title not in oldest or p.id < oldest[p.title]:
            oldest[p.title] = p.id
    return oldest


def shared_data_problem(configured: str | None, shared: Path) -> str | None:
    """Why the seed must not run on this `DATA_DIR`, or None. The shared data folder is the
    team's real data: seeded Won deals there would read as live business."""
    if not configured:
        return "DATA_DIR is not set, so the seed would write into the shared data folder"
    try:
        same = Path(configured).resolve() == shared.resolve()
    except OSError:
        same = False
    return "DATA_DIR is the shared data folder" if same else None


def script_changed(stored: str, path: Path) -> bool:
    """The script file differs from the text a production was analyzed from (whitespace and
    line endings aside)."""
    return script_text(path.read_bytes()).split() != stored.split()


def find_deal(
    entry: DealEntry, offers: Sequence[OfferSummary], recorded_id: int | None
) -> OfferSummary | None:
    """The live offer that already stands for this deal: the one the seed recorded for its
    brief, else one for the brand named in deals.yaml. Archived offers do not count."""
    live = [o for o in offers if o.archived_at is None]
    for o in live:
        if o.id == recorded_id:
            return o
    brand = fold(entry.brand)
    return next((o for o in sorted(live, key=lambda o: o.id) if fold(o.brand) == brand), None)


def status_steps(current: str, wanted: str) -> list[str]:
    """The status changes from `current` toward `wanted`; none when it is already there or
    further on (a user may have moved the deal on)."""
    if current not in DEAL_ORDER or wanted not in DEAL_ORDER:
        return []
    return list(DEAL_ORDER[DEAL_ORDER.index(current) + 1 : DEAL_ORDER.index(wanted) + 1])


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
        if slot.image_kind != "still":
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
        self.org_id = org_id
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
        productions = self.productions()
        kept, copies = copies_to_delete(productions)
        titles = {p.id: p.title for p in productions}
        if kept is None:
            print(f'  no exact "{KEPT_TITLE}" found: nothing to keep, nothing deleted')
            return
        print(f"  keep {kept}")
        if not copies:
            print("  none to delete")
            return
        listing = ", ".join(f'{i} "{titles[i]}"' for i in copies)
        if not self.args.clean_copies:
            print(f"  would delete {listing} (run with --clean-copies)")
            return
        if self.args.dry_run:
            print(f"  dry run, would delete {listing}")
            return
        for production_id in copies:
            self.clean_copy(production_id, titles[production_id])

    def clean_copy(self, production_id: int, title: str) -> bool:
        """Frees, unpublishes and deletes one copy. Deals are released until no deal holds a
        slot of the copy (a released Won deal can hand the slot to a Sent one), and archived
        only once the copy is gone. A copy that cannot be deleted is reported and left."""
        released: set[int] = set()
        for _ in range(MAX_RELEASE_PASSES):
            overview = self.overview()
            if overview is None:
                return False
            mine = [s for s in overview.slots if s.production_id == production_id]
            held = [(s.id, d.offer_id) for s in mine for d in s.deals if d.hold != "none"]
            if not held:
                break
            for slot_id, offer_id in held:
                if self.call(
                    "POST", f"/api/vault/slots/{slot_id}/release", json={"offer_id": offer_id}
                ):
                    released.add(offer_id)
                else:
                    print(f"  NOT deleted {production_id} {title!r}: a release failed")
                    return False
        else:
            print(f"  NOT deleted {production_id} {title!r}: deals still hold its slots")
            return False
        for slot in mine:
            self.call("PATCH", f"/api/vault/slots/{slot.id}", json={"published": False})
        if self.call("DELETE", f"/api/productions/{production_id}") is None:
            print(
                f"  NOT deleted {production_id} {title!r}: the app refused (see above)."
                f" Deals released from its slots: {sorted(released) or 'none'}; none archived"
            )
            return False
        print(f"  deleted production {production_id} {title!r}")
        for offer_id in sorted(released):
            if self.call("PATCH", f"/api/offers/{offer_id}", json={"archived": True}):
                print(f"  archived deal {offer_id} (it held a deleted copy's slots)")
        return True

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
        existing = oldest_by_title(self.productions())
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
                self.update_existing(production_id, entry, entity_id, members)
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

    def update_existing(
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
        reanalyze = self.wants_reanalyze(entry.title)
        stored = self.stored_text(production_id)
        if stored is not None and script_changed(stored, entry.file):
            if reanalyze:
                self.set_text(production_id, entry.file)
                print(f"  script of {entry.title} replaced from {entry.file.name}")
            else:
                print(
                    f"  WARNING script changed for {entry.title}; rerun with"
                    f' --reanalyze "{entry.title}" to apply (a new analysis makes new slots)'
                )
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
        if not reran and (reanalyze or not analysis.slots):
            if self.call("POST", f"/api/productions/{production_id}/analyze"):
                print(f"  analyzed {entry.title} ({production_id}) again")
        elif not patch:
            print(f"  exists {entry.title} ({production_id})")

    def wants_reanalyze(self, title: str) -> bool:
        wanted = {fold(t) for t in self.args.reanalyze}
        return "all" in wanted or fold(title) in wanted

    def stored_text(self, production_id: int) -> str | None:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT raw_text FROM productions WHERE id = ? AND org_id = ?",
                (production_id, self.org_id),
            ).fetchone()
        finally:
            conn.close()
        return None if row is None else str(row["raw_text"] or "")

    def set_text(self, production_id: int, path: Path) -> None:
        conn = connect()
        try:
            with conn:
                conn.execute(
                    "UPDATE productions SET raw_text = ? WHERE id = ? AND org_id = ?",
                    (script_text(path.read_bytes()), production_id, self.org_id),
                )
        finally:
            conn.close()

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
        state_path = data_dir() / DEAL_STATE_FILE
        recorded: dict[str, int] = (
            json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        )
        for entry in load_deals():
            r = self.call("GET", "/api/offers")
            live = _OFFERS.validate_json(r.content) if r else []
            found = find_deal(entry, live, recorded.get(entry.brief.name))
            if found is not None:
                steps = status_steps(found.status, entry.status)
                for status in steps:
                    self.call("PATCH", f"/api/offers/{found.id}", json={"status": status})
                moved = f", moved to {steps[-1]}" if steps else ""
                print(f"  exists {entry.brand} (offer {found.id}, {found.status}{moved})")
                continue
            text = entry.brief.read_text(encoding="utf-8")
            r = self.call("POST", "/api/briefs/parse", data={"text": text})
            if r is None:
                continue
            brief = r.json()
            r = self.call("POST", "/api/briefs/run", json={"brief": brief})
            events = sse_events(r.text) if r else []
            offer_id = events[-1].result_id if events else None
            if offer_id is None:
                self.fail(f"{entry.brief.name}: the run ended without an offer")
                continue
            recorded[entry.brief.name] = offer_id
            state_path.write_text(json.dumps(recorded, indent=2), encoding="utf-8")
            for status in status_steps("draft", entry.status):
                self.call("PATCH", f"/api/offers/{offer_id}", json={"status": status})
            print(f"  ran {entry.brand}: offer {offer_id} {entry.status}")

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
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--reanalyze", action="append", default=[], metavar="TITLE")
    parser.add_argument("--allow-shared-data", action="store_true")
    parser.add_argument("--skip-deals", action="store_true")
    args = parser.parse_args(argv)

    stdout: TextIO = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # Romanian titles; a Windows console is cp1252
    load_env()
    problem = shared_data_problem(os.environ.get("DATA_DIR"), shared_root() / "data")
    if problem and not args.allow_shared_data:
        print(f"refusing to run: {problem}.")
        print("Point DATA_DIR at a scratch copy of the data, or pass --allow-shared-data.")
        return 2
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
