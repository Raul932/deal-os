import sqlite3
from datetime import date

from app.models.schemas import Organization
from app.services.content import IngestedPost
from app.services.orgs import create_org
from app.services.prospects import (
    ProspectFound,
    list_prospects,
    looks_romanian,
    record_prospect,
    set_status,
    tiktok_found,
    youtube_found,
)
from app.services.tiktok_apify import TikTokAuthor, TikTokSeedPost
from app.services.youtube import ChannelStats, SearchHit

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
        SearchHit("v2", "UCnone", "None", "Vlog nou", "asta e si pentru voi"),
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
    assert len(p.reasons) == 3
    assert p.followers == 50000  # an unknown count never overwrites a known one
    assert p.first_seen == DAY and p.last_seen == date(2026, 12, 14)
    assert p.reasons[0].seen_on == date(2026, 12, 14)  # newest first


def test_same_sighting_twice_adds_no_reason(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    record_prospect(conn, org.id, found())
    assert reasons_count(conn) == 1


def test_same_author_two_sources_one_prospect(conn: sqlite3.Connection, org: Organization) -> None:
    record_prospect(conn, org.id, found())
    record_prospect(conn, org.id, found("@ANA", source="tiktok_search", subject="vlog romania"))
    [p] = list_prospects(conn, org.id)
    assert {r.source for r in p.reasons} == {"tiktok_hashtag", "tiktok_search"}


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
    record_prospect(conn, org.id, found("@three", url="https://t/3b"))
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
