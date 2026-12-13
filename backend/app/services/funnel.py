"""The funnel role of an offer line (#131, Part G), from the table in `config/funnel.yaml`: a
creator by their main platform, a Vault slot by its integration level, an owned event or a
catalog track by its kind. Never a model's answer. The role is shown only: it changes no match
score, no price and no ranking."""

from functools import cache
from pathlib import Path
from typing import Self, get_args

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from app.config import BACKEND_ROOT, Platform
from app.models.schemas import FunnelStage, IntegrationLevel, InternalKind

FUNNEL_PATH = BACKEND_ROOT / "config" / "funnel.yaml"


class FunnelConfig(BaseModel):
    """The role table: a stage per platform, per integration level and per asset kind. Every
    key must be a known platform, level or kind."""

    model_config = ConfigDict(extra="forbid")

    creators: dict[str, FunnelStage]
    slots: dict[str, FunnelStage]
    assets: dict[str, FunnelStage]

    @model_validator(mode="after")
    def _known_keys(self) -> Self:
        known = {
            "creators": set(get_args(Platform)),
            "slots": set(get_args(IntegrationLevel)),
            "assets": set(get_args(InternalKind)),
        }
        tables = {"creators": self.creators, "slots": self.slots, "assets": self.assets}
        for name, table in tables.items():
            unknown = sorted(set(table) - known[name])
            if unknown:
                raise ValueError(f"funnel.{name} has unknown keys: {', '.join(unknown)}")
            missing = sorted(known[name] - set(table))
            if missing:
                raise ValueError(f"funnel.{name} is missing keys: {', '.join(missing)}")
        return self


def read_funnel(path: Path) -> FunnelConfig:
    return FunnelConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@cache
def load_funnel() -> FunnelConfig:
    """The table of `config/funnel.yaml`, read once."""
    return read_funnel(FUNNEL_PATH)


def creator_role(platform: str | None) -> FunnelStage | None:
    """The role of a creator whose main platform is `platform`; None without one."""
    return load_funnel().creators.get(platform) if platform else None


def slot_role(level: str | None) -> FunnelStage | None:
    """The role of a Vault slot at this integration level; None without a level."""
    return load_funnel().slots.get(level) if level else None


def asset_role(kind: str) -> FunnelStage | None:
    """The role of an owned event or catalog track of this kind."""
    return load_funnel().assets.get(kind)
