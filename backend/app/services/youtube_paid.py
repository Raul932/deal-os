"""YouTube paid-promotion flags. The Data API exposes none, so they come from the Claude in
Chrome export `data/imports/chrome/youtube/<key>.json`: rows of `{videoId, url, paidPromotion,
evidence}`, read from the player response of each video page."""

import json
from collections.abc import Sequence
from pathlib import Path

from app.config import data_dir
from app.services.cache import JsonValue, as_dict, as_list, as_str
from app.services.content import IngestedPost


def paid_key(handle: str) -> str:
    """`@AndreiBanuta.` → `andreibanuta`: no `@`, no trailing dots, lowercase."""
    return handle.strip().lstrip("@").rstrip(".").lower()


def paid_import_path(handle: str) -> Path:
    return data_dir() / "imports" / "chrome" / "youtube" / f"{paid_key(handle)}.json"


def load_paid_flags(handle: str | None) -> dict[str, bool]:
    """videoId → paidPromotion for the channel; {} without a handle or a file."""
    if not handle:
        return {}
    path = paid_import_path(handle)
    if not path.is_file():
        return {}
    rows: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    flags: dict[str, bool] = {}
    for row in as_list(rows):
        item = as_dict(row)
        if video_id := as_str(item.get("videoId")):
            flags[video_id] = item.get("paidPromotion") is True
    return flags


def apply_paid_flags(posts: Sequence[IngestedPost], flags: dict[str, bool]) -> list[IngestedPost]:
    """Copies of the posts with `is_sponsored` set from the flags (False when not flagged)."""
    return [p.model_copy(update={"is_sponsored": flags.get(p.external_id, False)}) for p in posts]
