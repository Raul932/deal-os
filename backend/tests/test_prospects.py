import json
import sqlite3
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.config import FutureStarsConfig, FutureStarsSeeds, load_pricing
from app.models.db import connect, create_tables
from app.models.schemas import Organization, ProspectDiscovery
from app.services.content import IngestedPost
from app.services.orgs import create_org
from app.services.prospects import (
    ProspectFound,
    discover_prospects,
    list_prospects,
    looks_romanian,
    record_prospect,
    set_status,
    tiktok_found,
    youtube_found,
)
from app.services.tiktok_apify import TikTokAuthor, TikTokSeedPost
from app.services.youtube import ChannelStats, SearchHit, TrendingVideo, YouTubeClient

DAY = date(2026, 12, 12)


def found(
    handle: str = "@ana",
    *,
    source: str = "tiktok_hashtag",
    subject: str = "romania",
    url: str = "https://www.tiktok.com/@ana/video/1",
    day: date = DAY,
    followers: int | None = 42000,
    name: str = "Ana Pop",
) -> ProspectFound:
    return ProspectFound(
        name=name,
        platform="tiktok",
        source=source,  # pyright: ignore[reportArgumentType]
        subject=subject,
        evidence_url=url,
        seen_on=day,
        followers=followers,
        country="RO",
        tiktok_handle=handle,
    )


def reasons_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM star_prospect_reasons").fetchone()[0]


def test_looks_romanian() -> None:
    assert looks_romanian("ce faceți fraților")
    assert looks_romanian("asta e vlog nou si sunt aici")
    assert looks_romanian("București")
    assert not looks_romanian("best day ever")
    assert not looks_romanian("de la casa")
    assert not looks_romanian("")


def test_looks_romanian_rejects_other_languages() -> None:
    assert not looks_romanian("Mon île préférée, un âge de château")  # French
    assert not looks_romanian("Việt Nam đẹp quá, ăn ngon lắm")  # Vietnamese
    assert not looks_romanian("noi e voi si divertiamo")  # Italian
    assert not looks_romanian("Çok güzel bir gün, şimdi")  # Turkish cedilla
    assert looks_romanian("Aici în România, sunt acasă")  # ă/â/î with a Romanian word
    assert looks_romanian("Mulțumesc")  # comma-below ț alone
    assert not looks_romanian("română")  # one ă and no Romanian word


def _seed(handle: str, region: str | None, caption: str) -> TikTokSeedPost:
    post = IngestedPost(
        platform="tiktok",
        external_id=handle,
        url=f"https://www.tiktok.com/@{handle}/video/1",
        caption=caption,
        posted_at=None,
        views=None,
        comments_count=None,
    )
    return TikTokSeedPost(post, TikTokAuthor(handle, handle.title(), 10000, region, None))


def test_tiktok_found_filters_region() -> None:
    posts = [
        _seed("ro", "RO", "hello"),
        _seed("unknown", None, "ce faceți fraților"),
        _seed("us", "US", "ce faceți fraților"),
        _seed("unknown.en", None, "hello world"),
    ]
    result = tiktok_found(posts, "tiktok_hashtag", "romania", DAY)
    assert [f.tiktok_handle for f in result] == ["@ro", "@unknown"]
    assert result[0].followers == 10000 and result[0].evidence_url.endswith("/video/1")
    assert result[0].name == "Ro"


def test_youtube_found_filters_country() -> None:
    hits = [
        SearchHit("v1", "UCro", "Ro", "Vlog", "hello"),
        SearchHit("v2", "UCnone", "None", "Vlog nou", "sunt aici pentru voi"),
        SearchHit("v3", "UCus", "Us", "ce faceți fraților", ""),
    ]
    stats = {
        "UCro": ChannelStats("UCro", "Ro Channel", "@ro", None, 9000, "RO"),
        "UCnone": ChannelStats("UCnone", "None Channel", None, None, None, None),
        "UCus": ChannelStats("UCus", "Us Channel", "@us", None, 9000, "US"),
    }
    result = youtube_found(hits, stats, "youtube_search", "vlog", DAY)
    assert [f.youtube_channel_id for f in result] == ["UCro", "UCnone"]
    assert result[0].name == "Ro Channel" and result[0].youtube_handle == "@ro"
    assert result[0].evidence_url == "https://www.youtube.com/watch?v=v1"
    assert result[1].followers is None


def test_trending_checks_video_title_and_description() -> None:
    videos = [
        TrendingVideo(1, "v1", "UCa", "Mihai TV", None, None, "Azi în București, mulțumesc", ""),
        TrendingVideo(2, "v2", "UCb", "Mon Canal", None, None, "Mon île préférée", ""),
        TrendingVideo(3, "v3", "UCc", "Neutral", None, None, "vlog", "sunt aici pentru voi"),
    ]
    stats = {
        v.channel_id: ChannelStats(v.channel_id, v.channel_title, None, None, 1, None)
        for v in videos
    }
    result = youtube_found(videos, stats, "youtube_trending", "trending", DAY)
    assert [f.youtube_channel_id for f in result] == ["UCa", "UCc"]


def test_record_new_then_seen_again(conn: sqlite3.Connection, org: Organization) -> None:
    assert record_prospect(conn, org.id, found()) == "new"
    later = found(
        url="https://www.tiktok.com/@ana/video/2", day=date(2026, 12, 13), followers=50000
    )
    assert record_prospect(conn, org.id, later) == "seen_again"
    unknown = found(
        url="https://www.tiktok.com/@ana/video/3", day=date(2026, 12, 14), followers=None
    )
    assert record_prospect(conn, org.id, unknown) == "seen_again"
    [p] = list_prospects(conn, org.id)
    assert len(p.reasons) == 1  # one reason per seed, not per post
    assert p.reasons[0].evidence_url.endswith("/video/3")  # the newest sighting
    assert p.followers == 50000  # an unknown count never overwrites a known one
    assert p.first_seen == DAY and p.last_seen == date(2026, 12, 14)
    assert p.reasons[0].seen_on == date(2026, 12, 14)
    assert p.romanian_by == "country"


def test_same_sighting_twice_adds_no_reason(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    record_prospect(conn, org.id, found())
    assert reasons_count(conn) == 1


def test_same_author_two_sources_one_prospect(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    record_prospect(conn, org.id, found("@ANA", source="tiktok_search", subject="vlog romania"))
    [p] = list_prospects(conn, org.id)
    assert {r.source for r in p.reasons} == {"tiktok_hashtag", "tiktok_search"}


def test_reasons_count_seeds_not_posts(conn: sqlite3.Connection, org: Organization) -> None:
    for n in range(20):  # A: 20 posts under one hashtag
        record_prospect(conn, org.id, found("@a", url=f"https://www.tiktok.com/@a/video/{n}"))
    for seed in ("s1", "s2", "s3", "s4", "s5"):  # B: one post under each of 5 seeds
        record_prospect(conn, org.id, found("@b", subject=seed, url=f"https://x/{seed}"))
    assert [p.handles.tiktok_handle for p in list_prospects(conn, org.id)] == ["@b", "@a"]


def test_followers_stay_on_their_own_platform(conn: sqlite3.Connection, org: Organization) -> None:
    yt = ProspectFound(
        "Ana", "youtube", "youtube_search", "vlog", "https://yt/1", DAY, 120000, "RO",
        youtube_channel_id="UCana", tiktok_handle="@ana",
    )  # fmt: skip
    record_prospect(conn, org.id, yt)
    record_prospect(conn, org.id, found("@ana", followers=2000))  # TikTok, 2k fans
    [p] = list_prospects(conn, org.id)
    assert (p.platform, p.followers) == ("youtube", 120000)
    record_prospect(conn, org.id, yt)
    assert list_prospects(conn, org.id)[0].followers == 120000


def test_language_guess_is_labelled(conn: sqlite3.Connection, org: Organization) -> None:
    guess = ProspectFound(
        "Ion", "tiktok", "tiktok_hashtag", "romania", "https://t/1", DAY, 5000, None,
        tiktok_handle="@ion",
    )  # fmt: skip
    record_prospect(conn, org.id, guess)
    [p] = list_prospects(conn, org.id)
    assert (p.country, p.romanian_by) == (None, "language")
    record_prospect(conn, org.id, found("@ion", url="https://t/2"))  # a platform says RO
    assert list_prospects(conn, org.id)[0].romanian_by == "country"


def test_prospect_who_joins_the_watchlist_drops_out(
    conn: sqlite3.Connection, org: Organization
) -> None:
    record_prospect(conn, org.id, found("@ana"))
    record_prospect(conn, org.id, found("@bea", url="https://t/b"))
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Ana', 'tiktok', '@ana', ?, ?)",
        (org.id, DAY.isoformat(), DAY.isoformat()),
    )
    conn.execute(
        "INSERT INTO creators (org_id, name, is_roster, tiktok_handle, created_at)"
        " VALUES (?, 'Bea', 1, '@bea', '2026-12-01')",
        (org.id,),
    )
    assert record_prospect(conn, org.id, found("@ana")) == "known"
    assert list_prospects(conn, org.id) == []
    assert list_prospects(conn, org.id, "new") == []


def test_two_runs_at_once_make_no_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    first = connect()
    create_tables(first)
    org_id = create_org(first, "Acme").id
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def run() -> None:
        own = connect()
        try:
            barrier.wait()
            for n in range(25):
                record_prospect(own, org_id, found("@ana", url=f"https://t/{n}"))
        except BaseException as error:
            errors.append(error)
        finally:
            own.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert first.execute("SELECT COUNT(*) FROM star_prospects").fetchone()[0] == 1
    assert reasons_count(first) == 1
    first.close()


def test_name_alone_never_merges(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found("@ana"))
    record_prospect(conn, org.id, found("@other", url="https://www.tiktok.com/@other/video/1"))
    assert len(list_prospects(conn, org.id)) == 2


def test_roster_creator_skipped(conn: sqlite3.Connection, org: Organization) -> None:
    conn.execute(
        "INSERT INTO creators (org_id, name, is_roster, tiktok_handle, created_at)"
        " VALUES (?, 'Ana', 1, '@ana', '2026-12-01')",
        (org.id,),
    )
    assert record_prospect(conn, org.id, found()) == "known"
    assert list_prospects(conn, org.id) == []


def test_watchlist_creator_skipped_by_handle(conn: sqlite3.Connection, org: Organization) -> None:
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, youtube_handle, tiktok_handle,"
        " first_seen, last_seen) VALUES (?, 'Ana Altfel', 'youtube', '@anayt', '@Ana', ?, ?)",
        (org.id, DAY.isoformat(), DAY.isoformat()),
    )
    assert record_prospect(conn, org.id, found()) == "known"
    assert reasons_count(conn) == 0


def test_non_creator_skipped(conn: sqlite3.Connection, org: Organization) -> None:
    assert record_prospect(conn, org.id, found(name="HBO Max")) == "known"


def test_dismissed_stays_dismissed(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    [p] = list_prospects(conn, org.id)
    set_status(conn, org.id, p.id, "dismissed")
    again = found(url="https://www.tiktok.com/@ana/video/9", day=date(2026, 12, 20))
    assert record_prospect(conn, org.id, again) == "dismissed"
    assert reasons_count(conn) == 1
    [still] = list_prospects(conn, org.id, "dismissed")
    assert still.last_seen == DAY


def test_other_org_isolated(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    record_prospect(conn, org.id, found())
    assert record_prospect(conn, other.id, found()) == "new"
    assert len(list_prospects(conn, org.id)) == 1 and len(list_prospects(conn, other.id)) == 1
    [p] = list_prospects(conn, org.id)
    assert set_status(conn, other.id, p.id, "dismissed") is None


def test_list_prospects_order_and_filter(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found("@one", url="https://t/1"))
    record_prospect(conn, org.id, found("@two", url="https://t/2", day=date(2026, 12, 13)))
    record_prospect(conn, org.id, found("@three", url="https://t/3a"))
    record_prospect(conn, org.id, found("@three", subject="vlog", url="https://t/3b"))
    names = [p.handles.tiktok_handle for p in list_prospects(conn, org.id)]
    assert names == ["@three", "@two", "@one"]
    [p] = [p for p in list_prospects(conn, org.id) if p.handles.tiktok_handle == "@two"]
    set_status(conn, org.id, p.id, "shortlisted")
    assert [x.id for x in list_prospects(conn, org.id, "shortlisted")] == [p.id]


def test_set_status_note(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    [p] = list_prospects(conn, org.id)
    updated = set_status(conn, org.id, p.id, "shortlisted", "contact this week")
    assert updated is not None
    assert (updated.status, updated.note) == ("shortlisted", "contact this week")
    assert set_status(conn, org.id, 999, "shortlisted") is None


# --- The discovery run -------------------------------------------------------------------


def _tiktok_item(handle: str, region: str | None) -> dict[str, Any]:
    return {
        "id": f"74470000{abs(hash(handle)) % 10**8:08d}",
        "webVideoUrl": f"https://www.tiktok.com/@{handle}/video/1",
        "text": "ce faceți fraților",
        "createTimeISO": "2026-12-10T10:00:00.000Z",
        "playCount": 1000,
        "commentCount": 10,
        "authorMeta": {"name": handle, "nickName": handle.title(), "fans": 20000, "region": region},
    }


SEARCH = {
    "items": [
        {
            "id": {"videoId": "ytvid000001"},
            "snippet": {
                "channelId": "UCro",
                "channelTitle": "Ro",
                "title": "Vlog",
                "description": "",
            },
        },
        {
            "id": {"videoId": "ytvid000002"},
            "snippet": {
                "channelId": "UCus",
                "channelTitle": "Us",
                "title": "Vlog",
                "description": "",
            },
        },
    ]
}
CHANNELS = {
    "items": [
        {"id": "UCro", "snippet": {"title": "Ro Channel", "country": "RO"},
         "statistics": {"subscriberCount": "9000"}},
        {"id": "UCus", "snippet": {"title": "Us Channel", "country": "US"},
         "statistics": {"subscriberCount": "9000"}},
    ]
}  # fmt: skip


class Network:
    """One fake transport for Apify and the YouTube Data API, recording every request."""

    def __init__(self, tiktok: dict[str, list[dict[str, Any]] | int] | None = None) -> None:
        self.requests: list[httpx2.Request] = []
        # seed -> items, or an HTTP status to fail with
        self.tiktok = tiktok if tiktok is not None else {"romania": [_tiktok_item("ana", "RO")]}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.host == "api.apify.com":
            body = json.loads(request.content)
            seed = (body.get("hashtags") or body.get("searchQueries"))[0]
            answer = self.tiktok.get(seed, [])
            if isinstance(answer, int):
                return httpx2.Response(answer)
            return httpx2.Response(201, json=answer)
        path = request.url.path
        if path.endswith("/search"):
            return httpx2.Response(200, json=SEARCH)
        if path.endswith("/channels"):
            return httpx2.Response(200, json=CHANNELS)
        if path.endswith("/videos"):
            return httpx2.Response(200, json={"items": []})
        return httpx2.Response(404)

    def client(self) -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(self))


def _cfg(
    hashtags: list[str] | None = None,
    queries: list[str] | None = None,
    youtube_queries: list[str] | None = None,
    max_searches: int = 5,
) -> FutureStarsConfig:
    cfg = load_pricing().future_stars
    return cfg.model_copy(
        update={
            "seeds": FutureStarsSeeds(
                tiktok_hashtags=hashtags if hashtags is not None else ["romania"],
                tiktok_queries=queries if queries is not None else [],
                youtube_queries=youtube_queries if youtube_queries is not None else ["vlog"],
            ),
            "discovery": cfg.discovery.model_copy(update={"youtube_max_searches": max_searches}),
        }
    )


def _run(
    conn: sqlite3.Connection, org: Organization, net: Network, cfg: FutureStarsConfig
) -> ProspectDiscovery:
    http = net.client()
    return discover_prospects(conn, org.id, YouTubeClient("KEY", http), "TOKEN", http, DAY, cfg)


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)


@pytest.mark.usefixtures("data")
def test_discover_records_tiktok_and_youtube(conn: sqlite3.Connection, org: Organization) -> None:
    result = _run(conn, org, Network(), _cfg())
    assert result.new_prospects == 2  # @ana and the RO channel; the US channel is dropped
    names = {p.name for p in result.prospects}
    assert names == {"Ana", "Ro Channel"}
    assert {r.source for p in result.prospects for r in p.reasons} == {
        "tiktok_hashtag",
        "youtube_search",
    }


@pytest.mark.usefixtures("data")
def test_discover_skips_known(conn: sqlite3.Connection, org: Organization) -> None:
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Ana', 'tiktok', '@ana', ?, ?)",
        (org.id, DAY.isoformat(), DAY.isoformat()),
    )
    result = _run(conn, org, Network(), _cfg())
    assert result.skipped_known == 1
    assert {p.name for p in result.prospects} == {"Ro Channel"}


@pytest.mark.usefixtures("data")
def test_discover_one_seed_fails_others_kept(conn: sqlite3.Connection, org: Organization) -> None:
    net = Network({"broken": 402, "romania": [_tiktok_item("ana", "RO")]})
    result = _run(conn, org, net, _cfg(hashtags=["broken", "romania"], youtube_queries=[]))
    assert [p.name for p in result.prospects] == ["Ana"]
    [note] = [n for n in result.notes if "broken" in n]
    assert note.startswith("tiktok_hashtag 'broken' skipped") and "402" in note
    assert all("TOKEN" not in n and "KEY" not in n for n in result.notes)


def test_discover_no_keys_notes(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    result = discover_prospects(conn, org.id, None, None, None, DAY, _cfg())
    assert result.new_prospects == 0
    assert "APIFY_TOKEN is not set: TikTok search skipped" in result.notes
    assert "YOUTUBE_API_KEY is not set: YouTube search and trending skipped" in result.notes


@pytest.mark.usefixtures("data")
def test_discover_youtube_cap(conn: sqlite3.Connection, org: Organization) -> None:
    net = Network({})
    queries = [f"q{i}" for i in range(7)]
    result = _run(conn, org, net, _cfg(hashtags=[], youtube_queries=queries, max_searches=5))
    assert sum(r.url.path.endswith("/search") for r in net.requests) == 5
    assert "YouTube search: 2 queries past the limit of 5 skipped" in result.notes


@pytest.mark.usefixtures("data")
def test_discover_twice_no_network_no_duplicates(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _run(conn, org, Network(), _cfg())
    reasons = reasons_count(conn)

    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"reached the network: {request.url}")

    http = httpx2.Client(transport=httpx2.MockTransport(refuse))
    again = discover_prospects(conn, org.id, YouTubeClient("KEY", http), "TOKEN", http, DAY, _cfg())
    assert again.new_prospects == 0 and again.seen_again == 2
    assert reasons_count(conn) == reasons
    assert again.notes == []


@pytest.mark.usefixtures("data")
def test_discover_hides_dismissed(conn: sqlite3.Connection, org: Organization) -> None:
    first = _run(conn, org, Network(), _cfg())
    ana = next(p for p in first.prospects if p.name == "Ana")
    set_status(conn, org.id, ana.id, "dismissed")
    again = _run(conn, org, Network(), _cfg())
    assert "Ana" not in {p.name for p in again.prospects}


@pytest.mark.usefixtures("data")
def test_discover_counts_people_not_posts(conn: sqlite3.Connection, org: Organization) -> None:
    posts = [dict(_tiktok_item("ana", "RO"), webVideoUrl=f"https://t/@ana/{n}") for n in range(5)]
    for n, post in enumerate(posts):
        post["id"] = f"7447{n:012d}"
    result = _run(conn, org, Network({"romania": posts}), _cfg(youtube_queries=[]))
    assert (result.new_prospects, result.seen_again) == (1, 0)
    again = _run(conn, org, Network({"romania": posts}), _cfg(youtube_queries=[]))
    assert (again.new_prospects, again.seen_again) == (0, 1)


@pytest.mark.usefixtures("data")
def test_empty_apify_answer_is_noted_not_cached(
    conn: sqlite3.Connection, org: Organization
) -> None:
    net = Network({"romania": []})
    result = _run(conn, org, net, _cfg(youtube_queries=[]))
    assert any("'romania' skipped" in n and "no posts" in n for n in result.notes)
    net.tiktok = {"romania": [{"error": "nope"}]}
    again = _run(conn, org, net, _cfg(youtube_queries=[]))
    assert any("'romania' skipped" in n for n in again.notes)
    assert sum(r.url.host == "api.apify.com" for r in net.requests) == 2  # retried, not cached
    net.tiktok = {"romania": [_tiktok_item("ana", "RO")]}
    ok = _run(conn, org, net, _cfg(youtube_queries=[]))
    assert ok.new_prospects == 1 and ok.notes == []


@pytest.mark.usefixtures("data")
def test_discover_stops_at_the_deadline(conn: sqlite3.Connection, org: Organization) -> None:
    release = threading.Event()
    net = Network({"fast": [_tiktok_item("ana", "RO")]})

    def slow(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "api.apify.com" and b"slow" in request.content:
            release.wait(10)
            return httpx2.Response(201, json=[_tiktok_item("late", "RO")])
        return net(request)

    http = httpx2.Client(transport=httpx2.MockTransport(slow))
    cfg = _cfg(hashtags=["slow", "fast"], youtube_queries=[])
    started = time.monotonic()
    try:
        result = discover_prospects(
            conn, org.id, YouTubeClient("KEY", http), "TOKEN", http, DAY, cfg, deadline_s=0.3
        )
    finally:
        release.set()
    assert time.monotonic() - started < 5
    assert [p.name for p in result.prospects] == ["Ana"]
    assert any("'slow' not finished within the run limit" in n for n in result.notes)
