"""The organization's own inventory for Tier 2, from `config/internal_assets.yaml`, keyed by
org slug. Only owned events are offered today. An event is left out when one of its partners
is a competitor of the asking brand: sales never pitches a partner's competitor there."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.config import INTERNAL_ASSETS_PATH
from app.models.schemas import InternalAsset, InternalKind
from app.services.orgs import fold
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


def load_internal_assets(path: Path | None = None) -> dict[str, list[AssetEntry]]:
    """Every org's entries, in file order. Read on every call, so an edit needs no restart.
    A duplicate id within an org raises ValueError."""
    raw: object = yaml.safe_load((path or INTERNAL_ASSETS_PATH).read_text(encoding="utf-8"))
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("internal_assets.yaml must map org slugs to lists of entries")
    result: dict[str, list[AssetEntry]] = {}
    for slug, items in raw.items():  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(items, list):
            raise ValueError(f"internal_assets.yaml: {slug} must be a list")
        entries = [AssetEntry.model_validate(item) for item in items]  # pyright: ignore[reportUnknownVariableType]
        ids = [e.id for e in entries]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"internal_assets.yaml: {slug} repeats id {', '.join(duplicates)}")
        result[str(slug)] = entries  # pyright: ignore[reportUnknownArgumentType]
    return result


def _key(name: str) -> str:
    """A brand name with case, diacritics, spaces and punctuation ignored: Coca Cola = Coca-Cola."""
    return re.sub(r"[\W_]+", "", fold(name))


def owned_events(org_slug: str, asking: AskingBrand, path: Path | None = None) -> OwnedEvents:
    """The org's owned events for this brand, priced, in file order. An org with no entry
    gets none."""
    competitors = {_key(c) for c in asking.competitors}
    offered: list[InternalAsset] = []
    left_out: list[tuple[str, str]] = []
    for entry in load_internal_assets(path).get(org_slug, []):
        if entry.kind != "owned_event":
            continue
        rival = next((p for p in entry.partners if _key(p) in competitors), None)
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
    return OwnedEvents(offered=offered, left_out=left_out)
