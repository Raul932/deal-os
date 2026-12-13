"""Tracked links and promo codes for a deal's creators (#131). Pure: the same brand, deal and
creator always give the same link and code. Nothing here counts clicks or sales: that needs a
redirect service, out of scope."""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit, urlunsplit

from app.services.detection import fold

# A code keeps at most this many letters of the creator's name, before the deal id.
CODE_LETTERS = 10
# The code's letters when the name has none.
NO_LETTERS = "CREATOR"

_NOT_SLUG = re.compile(r"[^a-z0-9]+")
_NOT_LETTER = re.compile(r"[^A-Z]+")


def slug(text: str) -> str:
    """Folded (no diacritics), lower case, every run of other characters one `-`, no `-` at
    either end: "Ștefan Radu" → "stefan-radu"."""
    return _NOT_SLUG.sub("-", fold(text).lower()).strip("-")


def valid_landing(url: str) -> bool:
    """An http or https URL with a host and no whitespace. Anything else (`javascript:`, a bare
    word, a relative path) is refused."""
    if not url or any(c.isspace() for c in url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(host)


def tracked_link(landing_url: str, brand: str, offer_id: int, creator_name: str) -> str:
    """The landing page with `utm_source=<creator>`, `utm_medium=creator` and
    `utm_campaign=<brand>-<deal id>` added after its own query; its fragment stays at the end."""
    parts = urlsplit(landing_url)
    utm = "&".join(
        [
            f"utm_source={slug(creator_name) or 'creator'}",
            "utm_medium=creator",
            f"utm_campaign={slug(brand) or 'campaign'}-{offer_id}",
        ]
    )
    query = f"{parts.query}&{utm}" if parts.query else utm
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _letters(name: str) -> str:
    return _NOT_LETTER.sub("", fold(name).upper())[:CODE_LETTERS] or NO_LETTERS


def promo_codes(offer_id: int, creators: Sequence[tuple[int, str]]) -> dict[int, str]:
    """One code per (creator id, name): the name's letters in capitals, no diacritics or spaces,
    at most 10, then the deal id ("STEFANRADU42"). Two creators of the deal whose codes would be
    the same each get `-<creator id>` added, so no two creators share a code."""
    base = {creator_id: f"{_letters(name)}{offer_id}" for creator_id, name in creators}
    counts: dict[str, int] = {}
    for code in base.values():
        counts[code] = counts.get(code, 0) + 1
    return {
        creator_id: f"{code}-{creator_id}" if counts[code] > 1 else code
        for creator_id, code in base.items()
    }
