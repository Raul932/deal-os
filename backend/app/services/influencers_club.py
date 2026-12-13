"""Influencers.club discovery (#168): Romanian creators sorted by follower growth, one page per
request. Every page is cached to disk by its POST body (no date, no key), so the same filters
never call twice and a config change makes a new request. The key is added at send time only,
so it is never in the cache key, a cache file or an error."""

from dataclasses import dataclass

import httpx2

from app.config import FutureStarsInfluencersClub
from app.models.schemas import Platform
from app.services import cache
from app.services.cache import JsonValue, as_dict, as_int, as_list, as_str, cached

IC_URL = "https://api-dashboard.influencers.club/public/v1/discovery/?return_filter_values=true"
IC_TIMEOUT_S = 20.0
NAMESPACE = "influencers_club"


class InfluencersClubError(RuntimeError):
    """The call failed or the answer is not JSON. Never contains the key."""


@dataclass(frozen=True)
class IcCreator:
    platform: Platform
    user_id: str | None
    username: str  # without a leading `@`
    full_name: str | None
    picture: str | None
    followers: int | None  # None when unknown, never 0
    growth_pct: float | None  # follower growth in percent over the configured months
    channel_id: str | None  # Influencers.club gives no YouTube channel id: always None today


@dataclass(frozen=True)
class IcPage:
    creators: list[IcCreator]
    credits_left: float | None
    total: int | None
    cached: bool


def request_body(
    platform: Platform, cfg: FutureStarsInfluencersClub, page: int
) -> dict[str, JsonValue]:
    """The POST body, which is also the cache key. YouTube counts subscribers."""
    size_key, growth_key = (
        ("number_of_subscribers", "subscriber_growth")
        if platform == "youtube"
        else ("number_of_followers", "follower_growth")
    )
    return {
        "platform": platform,
        "paging": {"limit": cfg.page_size, "page": page},
        "sort": {"sort_by": "growth_rate", "sort_order": "desc"},
        "filters": {
            "location": [cfg.location],
            size_key: {"min": cfg.followers_min, "max": cfg.followers_max},
            growth_key: {
                "growth_percentage": cfg.growth_min_pct,
                "time_range_months": cfg.growth_months,
            },
        },
    }


def _number(value: JsonValue) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _creator(platform: Platform, item: JsonValue) -> IcCreator | None:
    if not isinstance(item, dict):
        return None
    profile = as_dict(item.get("profile"))
    raw = as_str(profile.get("username"))
    username = raw.strip().lstrip("@") if raw else ""
    if not username:
        return None
    return IcCreator(
        platform=platform,
        user_id=as_str(item.get("user_id")),
        username=username,
        full_name=as_str(profile.get("full_name")),
        picture=as_str(profile.get("picture")),
        followers=as_int(profile.get("followers")),
        growth_pct=_number(as_dict(item.get("matched_filters")).get("creator_growth")),
        channel_id=None,
    )


def parse_page(platform: Platform, answer: JsonValue) -> IcPage:
    """Accounts without a username, or that are not objects, are skipped."""
    body = as_dict(answer)
    creators = [c for item in as_list(body.get("accounts")) if (c := _creator(platform, item))]
    return IcPage(
        creators=creators,
        credits_left=_number(body.get("credits_left")),
        total=as_int(body.get("total")),
        cached=False,
    )


def is_cached(platform: Platform, cfg: FutureStarsInfluencersClub, page: int) -> bool:
    """True when this page is in the disk cache: reading it makes no call and costs no credit."""
    body = request_body(platform, cfg, page)
    return cache._path(NAMESPACE, body).is_file()  # pyright: ignore[reportPrivateUsage]


def fetch_page(
    platform: Platform,
    cfg: FutureStarsInfluencersClub,
    page: int,
    key: str,
    http: httpx2.Client | None = None,
    timeout_s: float = IC_TIMEOUT_S,
) -> IcPage:
    """One page of the search: from the disk cache when present, else one POST. Raises
    `InfluencersClubError` on an HTTP error, a failed call or a body that is not JSON; an
    error, or an answer with no `accounts` list, is never cached. `timeout_s` is the timeout of
    the call."""
    body = request_body(platform, cfg, page)
    was_cached = is_cached(platform, cfg, page)

    def fetch() -> JsonValue:
        client = http or httpx2.Client(timeout=timeout_s)
        try:
            response = client.post(
                IC_URL,
                headers={"Authorization": f"Bearer {key}"},
                json=body,
                timeout=timeout_s,
            )
        except httpx2.HTTPError as error:
            raise InfluencersClubError(f"{platform}: {type(error).__name__}") from None
        if response.status_code >= 300:
            raise InfluencersClubError(f"{platform}: HTTP {response.status_code}")
        try:
            answer: JsonValue = response.json()
        except ValueError:
            raise InfluencersClubError(f"{platform}: the answer is not JSON") from None
        if not isinstance(answer, dict) or not isinstance(answer.get("accounts"), list):
            raise InfluencersClubError(f"{platform}: the answer has no accounts")
        return answer

    parsed = parse_page(platform, cached(NAMESPACE, body, fetch))
    return IcPage(parsed.creators, parsed.credits_left, parsed.total, cached=was_cached)
