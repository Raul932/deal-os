"""Instagram posts from an Apify-shaped export in `data/imports/apify/instagram/<handle>.json`
(collected with Claude in Chrome, no Apify credits). Files only: no network call, and no file
means no Instagram posts."""

import json
from pathlib import Path

from app.config import data_dir
from app.services.cache import JsonValue, as_int, as_list, as_str
from app.services.content import POSTS_KEPT, IngestedPost


def _clean(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def import_path(handle: str) -> Path:
    return data_dir() / "imports" / "apify" / "instagram" / f"{_clean(handle)}.json"


def _caption(item: dict[str, JsonValue]) -> str | None:
    """The caption plus a last line naming co-author accounts the caption does not already
    mention (the owner excluded), so brand matching sees a brand's co-author account."""
    caption = as_str(item.get("caption"))
    owner = (as_str(item.get("ownerUsername")) or "").lower()
    text = (caption or "").lower()
    coauthors = [
        name
        for c in as_list(item.get("coauthors"))
        if (name := as_str(c)) and name.lower() != owner and f"@{name.lower()}" not in text
    ]
    if not coauthors:
        return caption
    line = "Co-authors: " + " ".join(f"@{name}" for name in coauthors)
    return f"{caption}\n{line}" if caption else line


def _post(item: dict[str, JsonValue]) -> IngestedPost | None:
    external_id = as_str(item.get("shortCode"))
    url = as_str(item.get("url"))
    if external_id is None or url is None:
        return None
    return IngestedPost(
        platform="instagram",
        external_id=external_id,
        url=url,
        caption=_caption(item),
        hashtags=[tag for t in as_list(item.get("hashtags")) if (tag := as_str(t))],
        posted_at=as_str(item.get("timestamp")),
        views=as_int(item.get("videoViewCount")),
        comments_count=as_int(item.get("commentsCount")),
        cover_image_url=None,
        is_sponsored=item.get("paidPartnershipLabel") is True or item.get("isSponsored") is True,
    )


def parse_items(items: list[JsonValue], limit: int = POSTS_KEPT) -> list[IngestedPost]:
    """The `limit` newest posts by date. Items that are not objects, or have no shortCode or
    URL, are skipped."""
    posts = [p for item in items if isinstance(item, dict) and (p := _post(item))]
    posts.sort(key=lambda p: p.posted_at or "", reverse=True)
    return posts[:limit]


def latest_posts(handle: str) -> list[IngestedPost]:
    path = import_path(handle)
    if not path.is_file():
        return []
    return parse_items(as_list(json.loads(path.read_text(encoding="utf-8"))))

