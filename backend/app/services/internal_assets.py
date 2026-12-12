"""The organization's own assets (#138: the `own_assets` table, through `own_assets`).
Tier 2 offers its owned events: an event is left out when one of its partners is a competitor
of the asking brand, since sales never pitches a partner's competitor there. A production's
analysis places the assets (owned events, catalog tracks) in fitting scenes with one Flash
call. `load_internal_assets` reads `config/internal_assets.yaml`, now only for the one-time
import."""

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import INTERNAL_ASSETS_PATH
from app.models.schemas import InternalAsset, InternalKind, Scene, SceneAnalysis
from app.services.cache import CacheMissError
from app.services.detection import fold
from app.services.llm import ModelClient, call_llm
from app.services.orgs import brand_key
from app.services.pitches import DIGIT, NUMBER_WORD
from app.services.pricing import internal_asset_price
from app.services.severity import AskingBrand, excluded_categories

if TYPE_CHECKING:
    from app.services.own_assets import AssetRow  # own_assets imports this module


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


def owned_events(assets: "Sequence[AssetRow]", asking: AskingBrand) -> OwnedEvents:
    """The organization's owned events for this brand, priced, in the order given. Other
    kinds of asset are skipped."""
    competitors = {brand_key(c) for c in asking.competitors}
    offered: list[InternalAsset] = []
    left_out: list[tuple[str, str]] = []
    for asset in assets:
        if asset.kind != "owned_event":
            continue
        rival = next((p for p in asset.partners if brand_key(p) in competitors), None)
        if rival is not None:
            left_out.append((asset.name, rival))
            continue
        offered.append(
            InternalAsset(
                id=asset.key,
                kind=asset.kind,
                name=asset.name,
                description=asset.description,
                price_eur=internal_asset_price(asset.price_eur),
            )
        )
    return OwnedEvents(offered=offered, left_out=left_out)


MAX_TRACKS_PER_DEAL = 2


def offered_tracks(
    assets: "Sequence[AssetRow]", category: str | None, exclusions: Iterable[str] = ()
) -> list[InternalAsset]:
    """The catalog tracks suited to the brief's category (#141), priced, highest price first,
    then by id. A track suits a category it was read for or given by hand, in any case or
    spelling of accents. A track with any category the brief's exclusions rule out is never
    offered. None without a category; other kinds of asset are skipped."""
    if not category:
        return []
    wanted = fold(category.strip())
    excluded = {fold(c) for c in excluded_categories(exclusions)}
    suited = [
        asset
        for asset in assets
        if asset.kind == "music_sync"
        and any(fold(c) == wanted for c in asset.categories)
        and not any(fold(c) in excluded for c in asset.categories)
    ]
    suited.sort(key=lambda a: (-a.price_eur, a.id))
    return [
        InternalAsset(
            id=asset.key,
            kind=asset.kind,
            name=asset.name,
            description=asset.description,
            price_eur=internal_asset_price(asset.price_eur),
        )
        for asset in suited
    ]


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
    asset: "AssetRow"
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


# The two placeholders `internal_assets.yaml` had before #138: placement calls cached with them
# in the prompt still replay under DEMO_MODE (`place_internal_assets`).
LEGACY_PLACEHOLDERS: list[dict[str, str]] = [
    {
        "id": "music-sync-placeholder-track",
        "kind": "music_sync",
        "name": "Placeholder catalog track (replace)",
        "description": (
            "Sync of a dance track from the group's catalog, played on screen at a party or concert"
        ),
    },
    {
        "id": "cameo-placeholder-creator",
        "kind": "cameo",
        "name": "Placeholder roster creator (replace)",
        "description": (
            "A cameo by one of the group's cameo-ready creators, seen in a crowd or public place"
        ),
    },
]


def ask_placements(
    listed: list[dict[str, str]],
    scenes: list[Scene] | list[SceneAnalysis],
    client: ModelClient | None,
) -> InternalPlacementList:
    user = json.dumps(
        {
            "assets": listed,
            "scenes": [
                {"scene_number": s.scene_number, "heading": s.heading, "text": s.text}
                for s in scenes
            ],
        },
        ensure_ascii=False,
    )
    return call_llm(
        "internal_placements", user, InternalPlacementList, client=client, check=check_placements
    )


def place_internal_assets(
    assets: "Sequence[AssetRow]",
    scenes: list[Scene] | list[SceneAnalysis],
    *,
    client: ModelClient | None = None,
) -> list[InternalSlotDraft]:
    """The organization's own assets placed in `scenes` (safe scenes only: the caller
    filters), by scene, then the order of `assets`. One Flash call; none when there are no
    assets or no scenes. A placement is dropped when its asset is unknown, its scene is not in
    `scenes` or its asset was already placed; a second asset of the same kind in a scene is
    dropped too, the first in `assets` order kept."""
    if not assets or not scenes:
        return []
    listed = [
        {"id": a.key, "kind": a.kind, "name": a.name, "description": a.description} for a in assets
    ]
    try:
        answer = ask_placements(listed, scenes, client)
    except CacheMissError:
        # DEMO_MODE: a placement cached before #138 listed the two yaml events and the two
        # placeholders. With only the imported events left, that answer is still the one to
        # replay. Its placeholder ids are unknown here, so the loop below drops them.
        if any(a.kind != "owned_event" for a in assets):
            raise
        answer = ask_placements([*listed, *LEGACY_PLACEHOLDERS], scenes, client)
    by_scene = {s.scene_number: s for s in scenes}
    chosen: dict[str, InternalPlacement] = {}
    known = {a.key for a in assets}
    for placement in answer.placements:
        if placement.asset_id in known and placement.scene_number in by_scene:
            chosen.setdefault(placement.asset_id, placement)
    taken: set[tuple[int, str]] = set()
    drafts: list[InternalSlotDraft] = []
    for asset in assets:
        placement = chosen.get(asset.key)
        if placement is None or (placement.scene_number, asset.kind) in taken:
            continue
        taken.add((placement.scene_number, asset.kind))
        drafts.append(
            InternalSlotDraft(
                scene_number=placement.scene_number,
                scene_heading=by_scene[placement.scene_number].heading,
                asset=asset,
                reason=placement.reason.strip(),
                value_eur=internal_asset_price(asset.price_eur),
            )
        )
    return sorted(drafts, key=lambda d: d.scene_number)
