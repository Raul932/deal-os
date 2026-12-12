"""YouTube paid-promotion flags from the Claude in Chrome export
`data/imports/chrome/youtube/<key>.json`: rows of `{videoId, url, paidPromotion, evidence}`,
read from the player response of each video page. The Data API flag
(`paidProductPlacementDetails`) is read by `youtube`; this export is the fallback."""

from collections.abc import Sequence
from pathlib import Path

from app.config import data_dir
from app.services.cache import as_dict, as_list, as_str
from app.services.content import IngestedPost
from app.services.import_files import path_under, read_json


def paid_key(handle: str) -> str:
    """`@AndreiBanuta.` → `andreibanuta`: no `@`, no trailing dots, lowercase."""
    return handle.strip().lstrip("@").rstrip(".").lower()


def _folder() -> Path:
    return data_dir() / "imports" / "chrome" / "youtube"


def paid_import_path(key: str) -> Path:
    return _folder() / f"{paid_key(key)}.json"


def load_paid_flags(
    handle: str | None, channel_id: str | None = None, warnings: list[str] | None = None
) -> dict[str, bool]:
    """videoId → paidPromotion for the channel, from the file named after its handle or, when
    there is none, its channel ID; {} without either. A malformed or oversized file gives {}
    and a reason in `warnings`."""
    for key in (handle, channel_id):
        if not key:
            continue
        path = path_under(_folder(), paid_key(key), ".json")
        if path is None or not path.is_file():
            continue
        return _flags(path, warnings)
    return {}


def _flags(path: Path, warnings: list[str] | None) -> dict[str, bool]:
    rows = read_json(path, warnings)
    flags: dict[str, bool] = {}
    for row in as_list(rows):
        item = as_dict(row)
        if video_id := as_str(item.get("videoId")):
            flags[video_id] = item.get("paidPromotion") is True
    return flags


def apply_paid_flags(posts: Sequence[IngestedPost], flags: dict[str, bool]) -> list[IngestedPost]:
    """Copies of the posts, paid when the API flag or the export flag says so. An export
    `false` never clears an API `true`."""
    return [
        p.model_copy(update={"is_sponsored": p.is_sponsored or flags.get(p.external_id, False)})
        for p in posts
    ]
