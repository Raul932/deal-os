import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import watchlist
from app.services.orgs import add_creator
from app.services.watchlist import ChromeDiscoveryRow, Found
from app.services.youtube import TrendingVideo
from tests.test_ledger import seed_sponsors


def test_chrome_discovery_accepts_a_datetime_post_date() -> None:
    row = ChromeDiscoveryRow.model_validate(
        {
            "platform": "tiktok",
            "handle": "@someone",
            "brand": "eMAG",
            "post_url": "https://www.tiktok.com/@someone/video/1",
            "posted_at": "2026-12-03T10:00:00+00:00",
            "disclosure": "#ad",
        }
    )
    assert row.posted_at == date(2026, 12, 3)


# --- Candidates and the two sources --------------------------------------------------------


DAY = date(2026, 12, 12)
FIXTURES = Path(__file__).parent / "fixtures"
DISCOVERY = FIXTURES / "chrome" / "discovery"
ROSTER_CHANNEL = "UCrosterstar0000000000001"


def recorded_trending() -> list[TrendingVideo]:
    """The trending fixture of test_youtube, mapped the way `YouTubeClient.trending` maps it."""
    chart = json.loads((FIXTURES / "youtube" / "videos_most_popular.json").read_text("utf-8"))
    channels = json.loads((FIXTURES / "youtube" / "channels_snippet.json").read_text("utf-8"))
    snippets = {c["id"]: c["snippet"] for c in channels["items"]}
    return [
        TrendingVideo(
            position=n,
            video_id=v["id"],
            channel_id=v["snippet"]["channelId"],
            channel_title=v["snippet"]["channelTitle"],
            channel_handle=snippets[v["snippet"]["channelId"]].get("customUrl"),
            avatar_url=snippets[v["snippet"]["channelId"]]["thumbnails"]["default"]["url"],
        )
        for n, v in enumerate(chart["items"], start=1)
    ]


@pytest.fixture
def seeded(conn: sqlite3.Connection, org: Organization) -> Organization:
    seed_sponsors(conn, org.id)
    add_creator(conn, org.id, CreatorCreate(name="Selly", tiktok_handle="@selly"))
    add_creator(conn, org.id, CreatorCreate(name="Roster Star", youtube_channel_id=ROSTER_CHANNEL))
    return org


def paid(handle: str, brand: str, day: date, platform: str = "tiktok") -> Found:
    field = {"tiktok": "tiktok_handle", "instagram": "instagram_handle"}[platform]
    return Found(
        name=handle,
        platform=platform,  # type: ignore[arg-type]
        source="paid_post",
        subject=brand,
        text=f"Paid post for {brand} on {day.isoformat()}",
        evidence_url=f"https://www.tiktok.com/@{handle}/video/{day.isoformat()}",
        seen_on=day,
        **{field: handle},
    )


def test_roster_creator_is_never_a_candidate(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    by_channel = Found(
        name="Some Title",
        platform="youtube",
        source="youtube_trending",
        subject="trending",
        text="Trending in Romania, position 1 on 2026-12-12",
        evidence_url="https://www.youtube.com/watch?v=x",
        seen_on=DAY,
        youtube_channel_id=ROSTER_CHANNEL,
    )
    by_handle = paid("SELLY", "eMAG", DAY)
    by_name = Found(
        name="ROSTER STÁR",
        platform="instagram",
        source="paid_post",
        subject="eMAG",
        text="Paid post for eMAG on 2026-12-12",
        evidence_url="https://www.instagram.com/p/1/",
        seen_on=DAY,
        instagram_handle="someoneelse",
    )
    for found in (by_channel, by_handle, by_name):
        assert watchlist.record_found(conn, seeded.id, found, DAY) == (None, False)
    assert watchlist.list_candidates(conn, seeded.id) == []


def test_same_person_from_both_sources_is_one_candidate_with_two_reasons(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    for found in watchlist.trending_found(recorded_trending(), DAY):
        watchlist.record_found(conn, seeded.id, found, DAY)
    found, _ = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    for f in found:
        watchlist.record_found(conn, seeded.id, f, DAY)
    outside = [c for c in watchlist.list_candidates(conn, seeded.id) if c.name == "Outside One"]
    assert len(outside) == 1
    assert {r.source for r in outside[0].reasons} == {"youtube_trending", "paid_post"}
    assert outside[0].handles.youtube_handle == "@outsideone"
    assert outside[0].handles.instagram_handle == "outsideone"


def test_reason_upsert_keeps_the_newest(conn: sqlite3.Connection, seeded: Organization) -> None:
    first, created = watchlist.record_found(
        conn, seeded.id, paid("fresh", "eMAG", date(2026, 12, 1)), DAY
    )
    assert created and first is not None
    for day in (date(2026, 12, 5), date(2026, 12, 1)):
        again, created = watchlist.record_found(conn, seeded.id, paid("fresh", "eMAG", day), DAY)
        assert (again, created) == (first, False)
    candidate = watchlist.get_candidate(conn, seeded.id, first)
    assert candidate is not None
    assert [(r.text, r.seen_on) for r in candidate.reasons] == [
        ("Paid post for eMAG on 2026-12-05", date(2026, 12, 5))
    ]


def test_discovery_skips_other_brands_bad_rows_and_bad_files(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    found, notes = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    assert "ghost" not in {f.instagram_handle for f in found}
    assert "@nodisclosure" not in {f.tiktok_handle for f in found}
    assert any("broken.json" in n for n in notes)
    assert any("emag.json" in n and "1 invalid row" in n for n in notes)
    newface = [f for f in found if f.tiktok_handle == "@newface"]
    assert {f.subject for f in newface} == {"eMAG", "Glovo"}
    assert (
        next(f for f in newface if f.subject == "Glovo").text == "Paid post for Glovo on 2026-12-08"
    )


def test_missing_discovery_directory_is_a_note(
    conn: sqlite3.Connection, seeded: Organization, tmp_path: Path
) -> None:
    found, notes = watchlist.discovery_found(conn, seeded.id, tmp_path / "nope")
    assert found == []
    assert len(notes) == 1


def test_channel_without_handle_is_a_candidate(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    for found in watchlist.trending_found(recorded_trending(), DAY):
        watchlist.record_found(conn, seeded.id, found, DAY)
    nohandle = [
        c for c in watchlist.list_candidates(conn, seeded.id) if c.name == "No Handle Channel"
    ]
    assert len(nohandle) == 1
    assert nohandle[0].handles.youtube_channel_id == "UCnohandle000000000000003"
    assert nohandle[0].handles.youtube_handle is None


def test_candidates_and_order_from_recorded_sources(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    for found in watchlist.trending_found(recorded_trending(), DAY):
        watchlist.record_found(conn, seeded.id, found, DAY)
    found, _ = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    for f in found:
        watchlist.record_found(conn, seeded.id, f, DAY)
    candidates = watchlist.list_candidates(conn, seeded.id)
    assert [c.name for c in candidates] == [
        "Outside One",
        "newface",
        "Double Hit",
        "No Handle Channel",
        "Sixth Channel",
        "Seventh Channel",
        "Eighth Channel",
    ]
    assert all(c.status == "candidate" for c in candidates)
    double = candidates[2]
    assert [r.text for r in double.reasons] == ["Trending in Romania, position 2 on 2026-12-12"]
    assert double.reasons[0].evidence_url == "https://www.youtube.com/watch?v=trendvid0002"
    assert [r.seen_on for r in candidates[1].reasons] == [date(2026, 12, 8), date(2026, 12, 5)]


def test_existing_watchlist_creator_is_linked_not_duplicated(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    creator, _ = add_creator(
        conn, seeded.id, CreatorCreate(name="Old Watch", is_roster=False, tiktok_handle="@oldwatch")
    )
    candidate_id, created = watchlist.record_found(
        conn, seeded.id, paid("oldwatch", "eMAG", DAY), DAY
    )
    assert created and candidate_id is not None
    candidate = watchlist.get_candidate(conn, seeded.id, candidate_id)
    assert candidate is not None
    assert (candidate.status, candidate.creator_id, candidate.name) == (
        "watching",
        creator.id,
        "Old Watch",
    )
