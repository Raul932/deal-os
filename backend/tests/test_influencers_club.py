import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.config import FutureStarsInfluencersClub, load_pricing
from app.models.schemas import Platform
from app.services import cache
from app.services.influencers_club import (
    IcCreator,
    InfluencersClubError,
    fetch_page,
    is_cached,
    parse_page,
    request_body,
)

FIXTURES = Path(__file__).parent / "fixtures" / "influencers_club"
KEY = "ic-test-key-do-not-store"


def fixture(platform: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{platform}.json").read_text(encoding="utf-8"))


@pytest.fixture
def cfg() -> FutureStarsInfluencersClub:
    return load_pricing().future_stars.influencers_club


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    return tmp_path


def client(
    answer: Any, status: int = 200, seen: list[httpx2.Request] | None = None
) -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        return httpx2.Response(status, json=answer)

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def failing_client() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("no HTTP call expected")

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_request_body_matches_the_cached_probe(cfg: FutureStarsInfluencersClub) -> None:
    # The real answers in data/cache/influencers_club/ are keyed by exactly this body.
    assert request_body("tiktok", cfg, 0) == {
        "platform": "tiktok",
        "paging": {"limit": 50, "page": 0},
        "sort": {"sort_by": "growth_rate", "sort_order": "desc"},
        "filters": {
            "location": ["Romania"],
            "number_of_followers": {"min": 1000, "max": 100000},
            "follower_growth": {"growth_percentage": 10, "time_range_months": 3},
        },
    }
    growth = request_body("tiktok", cfg, 0)["filters"]
    assert isinstance(growth, dict)
    pct = growth["follower_growth"]
    assert isinstance(pct, dict)
    assert type(pct["growth_percentage"]) is int  # 10 and 10.0 hash differently


def test_request_body_page(cfg: FutureStarsInfluencersClub) -> None:
    assert request_body("tiktok", cfg, 2)["paging"] == {"limit": cfg.page_size, "page": 2}


def test_request_body_tiktok(cfg: FutureStarsInfluencersClub) -> None:
    body = request_body("tiktok", cfg, 0)
    filters = body["filters"]
    assert isinstance(filters, dict)
    assert filters["number_of_followers"] == {"min": 1000, "max": 100000}
    assert body["sort"] == {"sort_by": "growth_rate", "sort_order": "desc"}
    assert "Authorization" not in json.dumps(body)


def test_request_body_youtube_uses_subscribers(cfg: FutureStarsInfluencersClub) -> None:
    body = request_body("youtube", cfg, 0)
    filters = body["filters"]
    assert isinstance(filters, dict)
    assert filters["number_of_subscribers"] == {"min": 1000, "max": 100000}
    assert filters["subscriber_growth"] == {"growth_percentage": 10, "time_range_months": 3}
    assert "number_of_followers" not in filters
    assert "follower_growth" not in filters


@pytest.mark.parametrize("platform", ["tiktok", "instagram", "youtube"])
def test_parse_fixture(platform: Platform) -> None:
    answer = fixture(platform)
    page = parse_page(platform, answer)
    first = answer["accounts"][0]
    assert page.cached is False
    assert len(page.creators) == len(answer["accounts"])
    creator = page.creators[0]
    assert creator.platform == platform
    assert creator.username == first["profile"]["username"].lstrip("@")
    assert not creator.username.startswith("@")
    assert creator.followers == first["profile"]["followers"]
    assert isinstance(creator.growth_pct, float)
    assert creator.growth_pct == first["matched_filters"]["creator_growth"]
    assert creator.user_id == first["user_id"]
    assert creator.channel_id is None


def test_parse_strips_at_from_youtube() -> None:
    page = parse_page("youtube", fixture("youtube"))
    assert page.creators[0].username == "sacalov.vision"


def test_parse_reads_total_and_credits() -> None:
    answer = fixture("tiktok")
    page = parse_page("tiktok", answer)
    assert page.total == answer["total"]
    assert page.credits_left == answer["credits_left"]


def test_parse_tolerates_missing_fields() -> None:
    answer = {"accounts": [{}, {"profile": {"username": "x", "followers": "12"}}, "junk"]}
    page = parse_page("tiktok", answer)  # pyright: ignore[reportArgumentType]
    assert page.creators == [
        IcCreator(
            platform="tiktok",
            user_id=None,
            username="x",
            full_name=None,
            picture=None,
            followers=12,
            growth_pct=None,
            channel_id=None,
        )
    ]
    assert page.total is None
    assert page.credits_left is None
    assert parse_page("tiktok", "junk").creators == []


def test_second_call_hits_cache(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    seen: list[httpx2.Request] = []
    first = fetch_page("tiktok", cfg, 0, KEY, client(fixture("tiktok"), seen=seen))
    assert first.cached is False
    assert len(seen) == 1
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(seen[0].content) == request_body("tiktok", cfg, 0)
    second = fetch_page("tiktok", cfg, 0, KEY, failing_client())
    assert second.cached is True
    assert second.creators == first.creators


def test_is_cached_sees_a_page_kept_only_in_the_old_local_cache(
    data: Path, cfg: FutureStarsInfluencersClub, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch_page("tiktok", cfg, 0, KEY, client(fixture("tiktok")))  # in this folder's cache
    monkeypatch.setattr(cache, "cache_root", lambda: data / "shared")  # the shared one is empty
    assert is_cached("tiktok", cfg, 0)
    page = fetch_page("tiktok", cfg, 0, KEY, failing_client())
    assert page.cached is True
    assert (data / "shared" / "influencers_club").is_dir()  # copied, not fetched
    assert not is_cached("tiktok", cfg, 1)


def test_key_not_in_cache_file(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    fetch_page("instagram", cfg, 0, KEY, client(fixture("instagram")))
    files = [p for p in (data / "cache").rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert KEY not in path.read_text(encoding="utf-8")


def test_http_error_raises(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    seen: list[httpx2.Request] = []
    with pytest.raises(InfluencersClubError) as error:
        fetch_page("tiktok", cfg, 0, KEY, client({"detail": "no credits"}, 402, seen))
    assert "402" in str(error.value)
    assert KEY not in str(error.value)
    with pytest.raises(InfluencersClubError):
        fetch_page("tiktok", cfg, 0, KEY, client({"detail": "no credits"}, 402, seen))
    assert len(seen) == 2  # the error answer was not cached


@pytest.mark.parametrize(
    "answer",
    [
        {"error": "insufficient credits"},
        {"accounts": None, "credits_left": 0},
        {"accounts": "none"},
        ["not", "a", "dict"],
    ],
)
def test_answer_without_accounts_is_not_cached(
    data: Path, cfg: FutureStarsInfluencersClub, answer: Any
) -> None:
    seen: list[httpx2.Request] = []
    for _ in range(2):
        with pytest.raises(InfluencersClubError) as error:
            fetch_page("tiktok", cfg, 0, KEY, client(answer, seen=seen))
        assert "no accounts" in str(error.value)
    assert len(seen) == 2
    assert not (data / "cache").exists() or not any((data / "cache").rglob("*.json"))


def test_empty_accounts_list_is_cached(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    page = fetch_page("tiktok", cfg, 0, KEY, client({"accounts": [], "total": 0}))
    assert page.creators == []
    assert fetch_page("tiktok", cfg, 0, KEY, failing_client()).cached is True


def test_call_timeout_is_passed(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    seen: list[httpx2.Request] = []
    fetch_page("tiktok", cfg, 0, KEY, client(fixture("tiktok"), seen=seen), timeout_s=3.5)
    assert seen[0].extensions["timeout"]["read"] == 3.5


def test_bad_json_raises(data: Path, cfg: FutureStarsInfluencersClub) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"not json")

    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    with pytest.raises(InfluencersClubError):
        fetch_page("youtube", cfg, 0, KEY, http)


def test_pricing_yaml_parses() -> None:
    future_stars = load_pricing().future_stars
    ic = future_stars.influencers_club
    assert ic.platforms == ["tiktok", "instagram", "youtube"]
    assert ic.location == "Romania"
    assert ic.page_size == 50
    assert type(ic.growth_min_pct) is int
    assert future_stars.profile_check.queue_size == 10
