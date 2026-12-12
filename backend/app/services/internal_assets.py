"""The organization's own inventory, from `config/internal_assets.yaml`, keyed by org slug.
Tier 2 offers its owned events: an event is left out when one of its partners is a competitor
of the asking brand, since sales never pitches a partner's competitor there. A production's
analysis places every kind of asset (catalog tracks, owned events, cameos) in fitting scenes
with one Flash call."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import INTERNAL_ASSETS_PATH
from app.models.schemas import InternalAsset, InternalKind, Scene, SceneAnalysis
from app.services.llm import ModelClient, call_llm
from app.services.orgs import brand_key
from app.services.pitches import DIGIT, NUMBER_WORD
from app.services.pricing import internal_asset_price
from app.services.severity import AskingBrand


class AssetEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: InternalKind
    name: str
    description: str
    base_price_eur: float = Field(gt=0)
    partners: list[str] = []


@dataclass(frozen=True)
class OwnedEvents:
    offered: list[InternalAsset]
    left_out: list[tuple[str, str]]  # (event name, the partner that competes with the brand)
    skipped: list[str] = field(default_factory=lambda: [])  # entries that could not be read


def load_internal_assets(
    path: Path | None = None, skipped: list[str] | None = None
) -> dict[str, list[AssetEntry]]:
    """Every org's entries, in file order. Read on every call, so an edit needs no restart.
    A bad entry (invalid fields, a repeated id) raises, unless `skipped` is given: then it is
    left out and its reason is appended to `skipped`."""
    raw: object = yaml.safe_load((path or INTERNAL_ASSETS_PATH).read_text(encoding="utf-8"))
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("internal_assets.yaml must map org slugs to lists of entries")
    result: dict[str, list[AssetEntry]] = {}
    for slug, items in raw.items():  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(items, list):
            raise ValueError(f"internal_assets.yaml: {slug} must be a list")
        entries: list[AssetEntry] = []
        for item in items:  # pyright: ignore[reportUnknownVariableType]
            try:
                entries.append(AssetEntry.model_validate(item))
            except ValidationError as error:
                if skipped is None:
                    raise
                skipped.append(f"{slug}: an entry is invalid ({error.error_count()} errors)")
        ids = [e.id for e in entries]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates and skipped is None:
            raise ValueError(f"internal_assets.yaml: {slug} repeats id {', '.join(duplicates)}")
        if duplicates and skipped is not None:
            seen: set[str] = set()
            kept: list[AssetEntry] = []
            for entry in entries:
                if entry.id in seen:
                    skipped.append(f"{slug}: repeated id {entry.id}")
                    continue
                seen.add(entry.id)
                kept.append(entry)
            entries = kept
        result[str(slug)] = entries  # pyright: ignore[reportUnknownArgumentType]
    return result


def owned_events(org_slug: str, asking: AskingBrand, path: Path | None = None) -> OwnedEvents:
    """The org's owned events for this brand, priced, in file order. An org with no entry
    gets none."""
    competitors = {brand_key(c) for c in asking.competitors}
    offered: list[InternalAsset] = []
    left_out: list[tuple[str, str]] = []
    skipped: list[str] = []
    for entry in load_internal_assets(path, skipped).get(org_slug, []):
        if entry.kind != "owned_event":
            continue
        rival = next((p for p in entry.partners if brand_key(p) in competitors), None)
        if rival is not None:
            left_out.append((entry.name, rival))
            continue
        offered.append(
            InternalAsset(
                id=entry.id,
                kind=entry.kind,
                name=entry.name,
                description=entry.description,
                price_eur=internal_asset_price(entry.base_price_eur),
            )
        )
    return OwnedEvents(offered=offered, left_out=left_out, skipped=skipped)


class InternalPlacement(BaseModel):
    """LLM schema: one asset placed in one scene."""

    asset_id: str
    scene_number: int
    reason: str = Field(min_length=1)


class InternalPlacementList(BaseModel):
    """LLM schema: the placements for a script."""

    placements: list[InternalPlacement]


@dataclass(frozen=True)
class InternalSlotDraft:
    scene_number: int
    scene_heading: str
    asset: AssetEntry
    reason: str
    value_eur: float


CURRENCY = re.compile(r"[€$£¥]|\b(?:eur|euro|euros|ron|lei|usd|gbp)\b", re.IGNORECASE)


def check_placements(answer: InternalPlacementList) -> None:
    """Rejects a reason with a digit, a currency or a number word: the price is `pricing.py`'s,
    the model never states one. Passed to `call_llm` as `check`, so it is retried, not cached."""
    for placement in answer.placements:
        reason = placement.reason
        if DIGIT.search(reason):
            raise ValueError("digits are not allowed in a reason: describe the fit in words")
        if CURRENCY.search(reason):
            raise ValueError("currency is not allowed in a reason: never state a price")
        if word := NUMBER_WORD.search(reason):
            raise ValueError(f"number word {word.group(0)!r} is not allowed in a reason")


def place_internal_assets(
    org_slug: str,
    scenes: list[Scene] | list[SceneAnalysis],
    *,
    client: ModelClient | None = None,
    path: Path | None = None,
) -> list[InternalSlotDraft]:
    """The org's own assets placed in `scenes` (safe scenes only: the caller filters), by
    scene, then file order. One Flash call; none when the org has no assets or there are no
    scenes. A placement is dropped when its asset is unknown, its scene is not in `scenes` or
    its asset was already placed; a second asset of the same kind in a scene is dropped too,
    the first in file order kept."""
    assets = load_internal_assets(path, []).get(org_slug, [])
    if not assets or not scenes:
        return []
    user = json.dumps(
        {
            "assets": [
                {"id": a.id, "kind": a.kind, "name": a.name, "description": a.description}
                for a in assets
            ],
            "scenes": [
                {"scene_number": s.scene_number, "heading": s.heading, "text": s.text}
                for s in scenes
            ],
        },
        ensure_ascii=False,
    )
    answer = call_llm(
        "internal_placements", user, InternalPlacementList, client=client, check=check_placements
    )
    by_scene = {s.scene_number: s for s in scenes}
    chosen: dict[str, InternalPlacement] = {}
    known = {a.id for a in assets}
    for placement in answer.placements:
        if placement.asset_id in known and placement.scene_number in by_scene:
            chosen.setdefault(placement.asset_id, placement)
    taken: set[tuple[int, str]] = set()
    drafts: list[InternalSlotDraft] = []
    for asset in assets:
        placement = chosen.get(asset.id)
        if placement is None or (placement.scene_number, asset.kind) in taken:
            continue
        taken.add((placement.scene_number, asset.kind))
        drafts.append(
            InternalSlotDraft(
                scene_number=placement.scene_number,
                scene_heading=by_scene[placement.scene_number].heading,
                asset=asset,
                reason=placement.reason.strip(),
                value_eur=internal_asset_price(asset.base_price_eur),
            )
        )
    return sorted(drafts, key=lambda d: d.scene_number)
