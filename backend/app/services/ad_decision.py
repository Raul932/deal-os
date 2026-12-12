"""The Claude-in-Chrome session's ad call on each exported item (`adDecision`, `adReason`) and
the brand an unconfirmed lead is for (#114). Layer 1 never reads these: only a paid label or a
disclosure term puts an item in the ledger."""

import re
from typing import Literal, get_args

from app.services.cache import JsonValue, as_list, as_str

AdDecision = Literal["paid", "suspected", "none"]
# Not after a word character or a dot: `collab@gmail.com` is an address, not a mention.
MENTION = re.compile(r"(?<![\w.@])@([A-Za-z0-9._]{2,30})")


def _handle(value: str | None) -> str | None:
    name = (value or "").strip().lstrip("@").rstrip(".").lower()
    return name or None


def ad_fields(item: dict[str, JsonValue]) -> tuple[AdDecision | None, str | None]:
    """The export's ad call, `None` when it is missing or not one of `AdDecision`, and its
    reason, trimmed."""
    decision = as_str(item.get("adDecision"))
    reason = (as_str(item.get("adReason")) or "").strip() or None
    if decision not in get_args(AdDecision):
        return None, reason
    return decision, reason  # type: ignore[return-value]


def story_brand(item: dict[str, JsonValue], creator: str | None = None) -> str | None:
    """A story's brand: its `partnerBrand`, else its first mention. The creator's own handle
    and an email address are never the brand."""
    me = _handle(creator)
    if (partner := _handle(as_str(item.get("partnerBrand")))) and partner != me:
        return partner
    for mention in as_list(item.get("mentions")):
        name = _handle(as_str(mention))
        if name and name != me and "@" not in name:
            return name
    return None


def post_brand(item: dict[str, JsonValue], creator: str | None) -> str | None:
    """A post's brand: its first co-author that is not the creator, then its owner when the
    owner is not the creator (a collab the brand posted), then the first `@mention` in the
    caption or text that is not the creator. `creator` `None` skips the owner rule."""
    me = _handle(creator)
    for coauthor in as_list(item.get("coauthors")):
        name = _handle(as_str(coauthor))
        if name and name != me:
            return name
    owner = _handle(as_str(item.get("ownerUsername")))
    if me is not None and owner and owner != me:
        return owner
    text = as_str(item.get("caption")) or as_str(item.get("text")) or ""
    for match in MENTION.finditer(text):
        name = _handle(match.group(1))
        if name and name != me:
            return name
    return None
