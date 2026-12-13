"""Instagram and TikTok stories from the Claude-in-Chrome export (#114):
`data/imports/chrome/stories/<platform>/<handle>.json`, with each story's screenshot in
`data/imports/chrome/<platform>/screens/story-<storyId>.png`, the folder #93 already reads for
post screenshots. Files only: no network call. A story expires after 24 hours, so a story with
no screenshot has no evidence and is skipped."""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.config import data_dir
from app.services.ad_decision import ad_fields, story_brand
from app.services.cache import JsonValue, as_list, as_str
from app.services.content import IngestedPost
from app.services.import_files import path_under, read_json, safe_name
from app.services.media import screenshot_path

StoryPlatform = Literal["instagram", "tiktok"]


def _clean(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def _folder(platform: StoryPlatform) -> Path:
    return data_dir() / "imports" / "chrome" / "stories" / platform


def import_path(platform: StoryPlatform, handle: str) -> Path:
    return _folder(platform) / f"{_clean(handle)}.json"


def external_id(story_id: str) -> str:
    return f"story-{story_id}"


def story_caption(item: dict[str, JsonValue]) -> str | None:
    """Text for Layer 1: when labelled, `@<partner>` first (so the tagged-account rule credits
    the partner) and the paid label, then the story's visible text, then every other tag."""
    lines: list[str] = []
    partner = (as_str(item.get("partnerBrand")) or "").strip().lstrip("@")
    labelled = item.get("paidPartnershipLabel") is True
    if labelled and partner:
        lines += [f"@{partner}", f"Paid partnership with {partner}"]
    if text := (as_str(item.get("visibleText")) or "").strip():
        lines.append(text)
    for m in as_list(item.get("mentions")):
        name = (as_str(m) or "").strip().lstrip("@")
        if name and not (labelled and name.lower() == partner.lower()):
            lines.append(f"@{name}")
    return "\n".join(lines) or None


# Date, "T", time with minutes at least, optional seconds and fraction, optional Z or offset.
_ISO_DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})?"
)


def capture_time(item: dict[str, JsonValue]) -> str | None:
    """The story's `capturedAt` as an ISO 8601 date-time with an offset, or None when it is
    not one. A value without an offset is read as UTC, as #174 does (#164)."""
    captured = as_str(item.get("capturedAt"))
    if captured is None or _ISO_DATE_TIME.fullmatch(captured) is None:
        return None
    try:
        parsed = datetime.fromisoformat(captured)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.isoformat()


def _story(
    platform: StoryPlatform,
    item: dict[str, JsonValue],
    warnings: list[str] | None,
    handle: str | None = None,
) -> IngestedPost | None:
    story_id = as_str(item.get("storyId"))
    url = as_str(item.get("url"))
    if story_id is None or url is None or not safe_name(story_id):
        return None
    if not screenshot_path(platform, external_id(story_id)).is_file():
        if warnings is not None:
            warnings.append(f"{platform} story {story_id}: no screenshot, skipped")
        return None
    decision, reason = ad_fields(item)
    return IngestedPost(
        platform=platform,
        external_id=external_id(story_id),
        url=url,
        caption=story_caption(item),
        posted_at=as_str(item.get("takenAt")),
        captured_at=capture_time(item),
        views=None,
        comments_count=None,
        is_sponsored=item.get("paidPartnershipLabel") is True,
        is_story=True,
        ad_decision=decision,
        ad_reason=reason,
        ad_brand=story_brand(item, handle),
    )


def latest_stories(
    platform: StoryPlatform, handle: str, warnings: list[str] | None = None
) -> list[IngestedPost]:
    """The handle's stories that have a screenshot; [] without a file. A bad name, a malformed
    file or a story without a screenshot is skipped with a reason in `warnings`."""
    path = path_under(_folder(platform), _clean(handle), ".json")
    if path is None:
        if warnings is not None:
            warnings.append(f"{platform} handle {handle!r} is not a plain name, skipped")
        return []
    if not path.is_file():
        return []
    items = as_list(read_json(path, warnings))
    return [
        s
        for item in items
        if isinstance(item, dict) and (s := _story(platform, item, warnings, handle))
    ]
