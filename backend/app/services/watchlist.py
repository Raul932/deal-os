"""The watchlist: outside creators found by a source with a reason and an evidence link,
ranked strongest first, promoted into `is_roster=false` creators and indexed."""

from datetime import date
from typing import Annotated

from pydantic import BaseModel, StringConstraints, field_validator

from app.models.schemas import Platform

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChromeDiscoveryRow(BaseModel):
    """One paid post found by the Claude-in-Chrome discovery run (#91), in
    `data/imports/chrome/discovery/*.json`."""

    platform: Platform
    handle: NonBlank
    display_name: str | None = None
    brand: NonBlank
    post_url: NonBlank
    posted_at: date
    disclosure: NonBlank

    @field_validator("posted_at", mode="before")
    @classmethod
    def _date_part(cls, value: object) -> object:
        if isinstance(value, str) and len(value) > 10:
            return value[:10]
        return value
