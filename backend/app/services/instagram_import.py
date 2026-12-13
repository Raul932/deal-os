"""Instagram posts from an Apify-shaped export in `data/imports/apify/instagram/<handle>.json`
(collected with Claude in Chrome, no Apify credits). Files only: no network call, and no file
means no Instagram posts."""

from pathlib import Path

from app.config import data_dir
from app.services.ad_decision import ad_fields, post_brand
from app.services.cache import JsonValue, as_int, as_list, as_str
from app.services.content import POSTS_KEPT, IngestedPost
from app.services.import_files import path_under, read_json, safe_name


def _clean(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def profiles_path() -> Path:
    """Follower counts the Chrome session read on each profile (#114):
    `[{"handle", "followers", "capturedAt"}]`."""
    return data_dir() / "imports" / "chrome" / "profiles" / "instagram.json"


def profile_followers(handle: str, warnings: list[str] | None = None) -> int | None:
    """The handle's follower count from the profiles file; `None` without a file or a row."""
    path = profiles_path()
    if not path.is_file():
        return None
    key = _clean(handle)
    for item in as_list(read_json(path, warnings)):
        if isinstance(item, dict) and _clean(as_str(item.get("handle")) or "") == key:
            followers = as_int(item.get("followers"))
            if followers is not None and followers >= 0:
                return followers
    return None


def _folder() -> Path:
    return data_dir() / "imports" / "apify" / "instagram"


def import_path(handle: str) -> Path:
    return _folder() / f"{_clean(handle)}.json"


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


def _post(item: dict[str, JsonValue], owner: str | None) -> IngestedPost | None:
    external_id = as_str(item.get("shortCode"))
    url = as_str(item.get("url"))
    if external_id is None or url is None or not safe_name(external_id):
        return None
    decision, reason = ad_fields(item)
    return IngestedPost(
        platform="instagram",
        external_id=external_id,
        url=url,
        caption=_caption(item),
        hashtags=[tag for t in as_list(item.get("hashtags")) if (tag := as_str(t))],
        posted_at=as_str(item.get("timestamp")),
        # Reel plays when the export has no view count (#158)
        views=as_int(item.get("videoViewCount")) or as_int(item.get("videoPlayCount")),
        comments_count=as_int(item.get("commentsCount")),
        cover_image_url=None,
        is_sponsored=item.get("paidPartnershipLabel") is True or item.get("isSponsored") is True,
        ad_decision=decision,
        ad_reason=reason,
        ad_brand=post_brand(item, owner),
    )


def parse_items(
    items: list[JsonValue], limit: int = POSTS_KEPT, owner: str | None = None
) -> list[IngestedPost]:
    """The `limit` newest posts by date. Items that are not objects, or have no shortCode or
    URL, are skipped."""
    posts = [p for item in items if isinstance(item, dict) and (p := _post(item, owner))]
    posts.sort(key=lambda p: p.posted_at or "", reverse=True)
    return posts[:limit]


def latest_posts(handle: str, warnings: list[str] | None = None) -> list[IngestedPost]:
    """The handle's posts; [] without a file. A bad name or a malformed or oversized file gives
    [] and a reason in `warnings`."""
    path = path_under(_folder(), _clean(handle), ".json")
    if path is None:
        if warnings is not None:
            warnings.append(f"instagram handle {handle!r} is not a plain name, skipped")
        return []
    if not path.is_file():
        return []
    return parse_items(as_list(read_json(path, warnings)), owner=_clean(handle))
