import json
import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import watchlist
from app.services.content import IngestedPost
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
    for found in (by_channel, by_handle):
        assert watchlist.record_found(conn, seeded.id, found, DAY) == (None, False)
    assert watchlist.list_candidates(conn, seeded.id) == []


def test_a_display_name_alone_is_never_the_same_person(
    conn: sqlite3.Connection, seeded: Organization
) -> None:  # I1
    same_name = Found(
        name="ROSTER STÁR",
        platform="instagram",
        source="paid_post",
        subject="eMAG",
        text="Paid post for eMAG on 2026-12-12",
        evidence_url="https://www.instagram.com/p/1/",
        seen_on=DAY,
        instagram_handle="someoneelse",
    )
    cid, created = watchlist.record_found(conn, seeded.id, same_name, DAY)
    assert created and cid is not None  # not dropped as the roster creator
    trending = Found(
        name="someoneelse",
        platform="youtube",
        source="youtube_trending",
        subject="trending",
        text="Trending in Romania, position 1 on 2026-12-12",
        evidence_url="https://www.youtube.com/watch?v=x",
        seen_on=DAY,
        youtube_channel_id="UCstranger00000000000001",
        youtube_handle="@stranger",
    )
    renamed = replace(trending, name="ROSTER STAR")
    assert watchlist.record_found(conn, seeded.id, renamed, DAY) == (None, False)
    candidate = watchlist.get_candidate(conn, seeded.id, cid)
    assert candidate is not None
    assert candidate.handles.youtube_channel_id is None
    assert [r.source for r in candidate.reasons] == ["paid_post"]


def record_both(conn: sqlite3.Connection, org_id: int) -> None:
    """Paid posts first, then the trending chart, as `discover` runs them."""
    found, _ = watchlist.discovery_found(conn, org_id, DISCOVERY)
    for f in [*found, *watchlist.trending_found(recorded_trending(), DAY)]:
        watchlist.record_found(conn, org_id, f, DAY)


def test_same_person_from_both_sources_is_one_candidate_with_two_reasons(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    record_both(conn, seeded.id)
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


def test_discovery_skips_bad_rows_and_bad_files(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    found, notes = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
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


def test_trending_alone_never_makes_a_candidate(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    for found in watchlist.trending_found(recorded_trending(), DAY):
        assert watchlist.record_found(conn, seeded.id, found, DAY) == (None, False)
    assert watchlist.list_candidates(conn, seeded.id) == []


def test_brand_outside_the_catalog_still_makes_a_candidate(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    found, _ = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    ghost = [f for f in found if f.instagram_handle == "ghost"]
    assert [(f.subject, f.text) for f in ghost] == [
        ("notincatalog", "Paid post for NotInCatalog on 2026-12-09")
    ]
    candidate_id, created = watchlist.record_found(conn, seeded.id, ghost[0], DAY)
    assert created and candidate_id is not None


def test_catalog_brand_is_named_as_in_the_catalog(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    found, _ = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    subjects = {f.subject for f in found if f.tiktok_handle == "@newface"}
    assert subjects == {"eMAG", "Glovo"}


@pytest.mark.parametrize(
    "name",
    [
        "IGN",
        "Brawl Stars",
        "HBO Max",
        "AmmA Music & Sound",
        "Paramount Pictures",
        "PlayStation",
        "Florin Salam - Topic",
        "Blink Studio",
        "eMAG",  # a catalog brand's own channel
    ],
)
def test_non_creators_are_dropped_from_every_source(
    conn: sqlite3.Connection, seeded: Organization, name: str
) -> None:
    as_paid = Found(
        name=name,
        platform="instagram",
        source="paid_post",
        subject="Glovo",
        text="Paid post for Glovo on 2026-12-12",
        evidence_url="https://www.instagram.com/p/x/",
        seen_on=DAY,
        instagram_handle="somechannel",
    )
    assert watchlist.is_non_creator(conn, seeded.id, name)
    assert watchlist.record_found(conn, seeded.id, as_paid, DAY) == (None, False)


@pytest.mark.parametrize("name", ["Ionut Florea", "Tzanca Uraganu", "Bogdan DLP", "Klorna"])
def test_creators_pass_the_filter(
    conn: sqlite3.Connection, seeded: Organization, name: str
) -> None:
    assert not watchlist.is_non_creator(conn, seeded.id, name)


def test_candidates_and_order_from_recorded_sources(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    record_both(conn, seeded.id)
    candidates = watchlist.list_candidates(conn, seeded.id)
    # Paid-post candidates only: trending channels with no paid post are not added.
    assert [c.name for c in candidates] == ["Outside One", "newface", "ghost"]
    assert all(c.status == "candidate" for c in candidates)
    trending = next(r for r in candidates[0].reasons if r.source == "youtube_trending")
    assert trending.text == "Trending in Romania, position 4 on 2026-12-12"
    assert trending.evidence_url == "https://www.youtube.com/watch?v=trendvid0004"
    assert [r.seen_on for r in candidates[1].reasons] == [date(2026, 12, 8), date(2026, 12, 5)]


def test_paid_post_candidates_rank_before_others(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    trend_only = watchlist._insert_candidate(  # pyright: ignore[reportPrivateUsage]
        conn, seeded.id, paid("trendy", "x", DAY), DAY, name="Trendy"
    )
    for subject in ("trending", "trending2"):
        conn.execute(
            "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url,"
            " seen_on) VALUES (?, 'youtube_trending', ?, 'Trending in Romania, position 1 on"
            " 2026-12-12', 'https://www.youtube.com/watch?v=t', '2026-12-12')",
            (trend_only, subject),
        )
    watchlist.record_found(conn, seeded.id, paid("payer", "eMAG", date(2026, 11, 1)), DAY)
    assert [c.name for c in watchlist.list_candidates(conn, seeded.id)] == ["payer", "Trendy"]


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


# --- Promotion and discovery -------------------------------------------------------------


class FakeTrending:
    """A YouTube client whose trending chart is the recorded fixture. `videos()` returns the
    posts in `paid` (video id -> description) with the API paid flag, and records each call."""

    def __init__(self, paid: dict[str, str] | None = None) -> None:
        self.paid = paid or {}
        self.asked: list[list[str]] = []

    def trending(self, day: date, region: str = "RO", limit: int = 50) -> list[TrendingVideo]:
        return recorded_trending()

    def videos(self, ids: Sequence[str]) -> list[IngestedPost]:
        self.asked.append(list(ids))
        return [paid_video(vid, self.paid[vid]) for vid in ids if vid in self.paid]


def paid_video(video_id: str, description: str) -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title="Vlog",
        caption=description,
        posted_at="2026-12-10T18:00:00Z",
        views=None,
        comments_count=None,
        is_sponsored=True,
    )


def test_trending_paid_video_names_the_catalog_brand(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    posts = [paid_video("trendvid0004", "Comanda pe eMAG, link in descriere")]
    (found,) = watchlist.trending_paid_found(conn, seeded.id, recorded_trending(), posts)
    assert (found.source, found.subject, found.platform) == ("paid_post", "eMAG", "youtube")
    assert found.text == "Paid post for eMAG on 2026-12-10 (YouTube paid promotion label)"
    assert found.evidence_url == "https://www.youtube.com/watch?v=trendvid0004"
    assert found.seen_on == date(2026, 12, 10)
    assert (found.youtube_channel_id, found.youtube_handle, found.name) == (
        "UCoutsideone0000000000004",
        "@outsideone",
        "Outside One",
    )


def test_trending_paid_video_outside_the_catalog(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    posts = [
        paid_video("trendvid0006", "Multumim @NewBrandRo pentru sustinere"),
        paid_video("trendvid0007", "Video sustinut de un partener"),
    ]
    found = watchlist.trending_paid_found(conn, seeded.id, recorded_trending(), posts)
    assert [(f.subject, f.text) for f in found] == [
        ("newbrandro", "Paid post for NewBrandRo on 2026-12-10 (YouTube paid promotion label)"),
        (
            "unnamed",
            "Paid post for a brand it does not name on 2026-12-10 (YouTube paid promotion label)",
        ),
    ]


def test_trending_paid_brand_is_never_a_link_or_the_channel_itself(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    """Seen on 2026-12-12: a TikTok link in the description became the brand."""
    posts = [
        paid_video("trendvid0006", "Descopera Richer!\nTiktok: https://www.tiktok.com/@sixth"),
        paid_video("trendvid0007", "Abonati-va la @seventhchannel"),
    ]
    found = watchlist.trending_paid_found(conn, seeded.id, recorded_trending(), posts)
    assert [f.subject for f in found] == ["unnamed", "unnamed"]


def test_trending_video_without_the_paid_flag_is_not_paid(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    post = paid_video("trendvid0004", "eMAG").model_copy(update={"is_sponsored": False})
    assert watchlist.trending_paid_found(conn, seeded.id, recorded_trending(), [post]) == []


def test_discover_makes_candidates_from_paid_trending_videos(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:
    (discovery_files / "emag.json").unlink()
    yt = FakeTrending({"trendvid0001": "eMAG", "trendvid0006": "Comanda pe eMAG"})
    result, _ = watchlist.discover(conn, seeded.id, yt, DAY, 0)  # type: ignore[arg-type]
    assert yt.asked == [[v.video_id for v in recorded_trending()]]
    (sixth,) = result.candidates  # the roster channel (trendvid0001) never becomes one
    assert sixth.name == "Sixth Channel"
    assert {(r.source, r.text) for r in sixth.reasons} == {
        ("paid_post", "Paid post for eMAG on 2026-12-10 (YouTube paid promotion label)"),
        ("youtube_trending", "Trending in Romania, position 6 on 2026-12-12"),
    }
    assert any("2 paid videos (paid promotion label), 1 new candidate" in n for n in result.notes)


@pytest.fixture
def discovery_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "discovery"
    target.mkdir()
    (target / "emag.json").write_bytes((DISCOVERY / "emag.json").read_bytes())
    monkeypatch.setattr(watchlist, "discovery_dir", lambda: target)
    return target


def _creators(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM creators WHERE org_id = ? ORDER BY id", (org_id,)).fetchall()


def test_promotion_fails_without_a_reason(conn: sqlite3.Connection, seeded: Organization) -> None:
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'Bare', 'tiktok', '@bare', '2026-12-12', '2026-12-12')",
        (seeded.id,),
    )
    before = len(_creators(conn, seeded.id))
    with pytest.raises(watchlist.MissingReasonError):
        watchlist.watch_candidate(conn, seeded.id, 1)
    conn.execute(
        "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url, seen_on)"
        " VALUES (1, 'youtube_trending', 'trending', 'Trending in Romania, position 1 on"
        " 2026-12-12', 'https://www.youtube.com/watch?v=t', '2026-12-12')"
    )
    with pytest.raises(watchlist.MissingReasonError):  # trending alone never promotes
        watchlist.watch_candidate(conn, seeded.id, 1)
    assert len(_creators(conn, seeded.id)) == before
    candidate = watchlist.get_candidate(conn, seeded.id, 1)
    assert candidate is not None and candidate.status == "candidate"


def test_promotion_creates_an_outside_creator(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    cid, _ = watchlist.record_found(conn, seeded.id, paid("fresh", "eMAG", DAY), DAY)
    assert cid is not None
    result = watchlist.watch_candidate(conn, seeded.id, cid)
    assert result is not None
    candidate, creator_id = result
    assert creator_id is not None
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
    assert (row["name"], row["is_roster"], row["tiktok_handle"]) == ("fresh", 0, "fresh")
    assert (candidate.status, candidate.creator_id) == ("watching", creator_id)
    assert watchlist.watch_candidate(conn, seeded.id, cid) == (candidate, None)


def test_promotion_refuses_a_roster_name_clash(
    conn: sqlite3.Connection, seeded: Organization
) -> None:
    cid, _ = watchlist.record_found(conn, seeded.id, paid("later", "eMAG", DAY), DAY)
    assert cid is not None
    add_creator(conn, seeded.id, CreatorCreate(name="Later"))
    with pytest.raises(watchlist.RosterClashError) as error:
        watchlist.watch_candidate(conn, seeded.id, cid)
    assert error.value.args[0] == "Later"


def test_discover_tops_up_to_n_and_is_idempotent(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:
    yt = FakeTrending()
    first, queue = watchlist.discover(conn, seeded.id, yt, DAY, 2)  # type: ignore[arg-type]
    assert first.new_candidates == 3  # Outside One, newface, ghost: no trending-only channel
    assert len(first.promoted_ids) == 2 and len(queue) == 2
    assert [c.name for c in first.candidates if c.status == "watching"] == [
        "Outside One",
        "newface",
    ]
    reasons = conn.execute("SELECT COUNT(*) FROM watch_reasons").fetchone()[0]
    second, queue = watchlist.discover(conn, seeded.id, yt, DAY, 2)  # type: ignore[arg-type]
    assert (second.new_candidates, second.promoted_ids, queue) == (0, [], [])
    assert len(second.candidates) == 3
    assert sum(c.status == "watching" for c in second.candidates) == 2
    assert conn.execute("SELECT COUNT(*) FROM watch_reasons").fetchone()[0] == reasons
    assert len(_creators(conn, seeded.id)) == 4  # 2 roster + 2 promoted


def test_dismissed_candidate_is_never_auto_promoted(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:
    found, _ = watchlist.discovery_found(conn, seeded.id, DISCOVERY)
    for f in found:
        watchlist.record_found(conn, seeded.id, f, DAY)
    outside = next(c for c in watchlist.list_candidates(conn, seeded.id) if c.name == "Outside One")
    watchlist.dismiss_candidate(conn, seeded.id, outside.id)
    result, _ = watchlist.discover(conn, seeded.id, FakeTrending(), DAY, 15)  # type: ignore[arg-type]
    again = next(c for c in result.candidates if c.id == outside.id)
    assert again.status == "dismissed"
    assert {r.source for r in again.reasons} == {"youtube_trending", "paid_post"}
    assert outside.id not in result.promoted_ids
    assert all(c.status == "watching" for c in result.candidates if c.id != outside.id)


def test_discover_without_youtube_still_reads_paid_posts(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:
    result, _ = watchlist.discover(conn, seeded.id, None, DAY, 0)
    assert any("YOUTUBE_API_KEY" in n for n in result.notes)
    assert {c.name for c in result.candidates} == {"Outside One", "newface", "ghost"}


def test_discover_notes_creators_without_a_chrome_export(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:
    result, queue = watchlist.discover(conn, seeded.id, None, DAY, 15)
    assert "TikTok @newface has no Chrome export: indexing will use Apify" in result.notes
    assert "Instagram outsideone has no import file yet: indexing needs one (#91)" in result.notes
    newface = next(c for c in result.candidates if c.name == "newface")
    assert newface.creator_id in queue
    outside = next(c for c in result.candidates if c.name == "Outside One")
    assert outside.creator_id in queue  # Instagram creators are indexed too (#106)


# --- Review fixes (#110) -----------------------------------------------------------------


def trending_for(name: str, channel: str, handle: str) -> Found:
    return Found(
        name=name,
        platform="youtube",
        source="youtube_trending",
        subject="trending",
        text="Trending in Romania, position 1 on 2026-12-12",
        evidence_url="https://www.youtube.com/watch?v=t",
        seen_on=DAY,
        youtube_channel_id=channel,
        youtube_handle=handle,
    )


def test_trending_never_fills_ids_on_a_name_only_match(
    conn: sqlite3.Connection, seeded: Organization
) -> None:  # I1
    cid, _ = watchlist.record_found(
        conn, seeded.id, replace(paid("andrei123", "eMAG", DAY), name="Andrei"), DAY
    )
    assert cid is not None
    stranger = trending_for("Andrei", "UCxyz00000000000000000001", "@andrei")
    assert watchlist.record_found(conn, seeded.id, stranger, DAY) == (None, False)
    candidate = watchlist.get_candidate(conn, seeded.id, cid)
    assert candidate is not None
    assert (candidate.handles.youtube_channel_id, candidate.handles.youtube_handle) == (None, None)


def test_manual_reason_never_lands_on_another_creators_candidate(
    conn: sqlite3.Connection, seeded: Organization
) -> None:  # I2
    cid, _ = watchlist.record_found(conn, seeded.id, paid("x", "eMAG", DAY), DAY)
    assert cid is not None
    first = watchlist.watch_candidate(conn, seeded.id, cid)
    assert first is not None and first[1] is not None
    other, _ = add_creator(
        conn, seeded.id, CreatorCreate(name="Creator B", is_roster=False, tiktok_handle="@x")
    )
    watchlist.record_manual_reasons(conn, seeded.id, [other.id], DAY)
    original = watchlist.get_candidate(conn, seeded.id, cid)
    assert original is not None and [r.source for r in original.reasons] == ["paid_post"]
    linked = conn.execute(
        "SELECT id FROM watch_candidates WHERE creator_id = ?", (other.id,)
    ).fetchone()
    assert linked is not None and linked["id"] != cid
    mine = watchlist.get_candidate(conn, seeded.id, linked["id"])
    assert mine is not None and [r.source for r in mine.reasons] == ["manual"]


def test_promotion_links_an_existing_creator_by_handle_not_name(
    conn: sqlite3.Connection, seeded: Organization
) -> None:  # I3
    existing, _ = add_creator(
        conn,
        seeded.id,
        CreatorCreate(name="Andreea Popescu", is_roster=False, tiktok_handle="@andreea"),
    )
    conn.execute(
        "INSERT INTO watch_candidates (org_id, name, platform, tiktok_handle, first_seen,"
        " last_seen) VALUES (?, 'andreea', 'tiktok', '@andreea', '2026-12-12', '2026-12-12')",
        (seeded.id,),
    )
    conn.execute(
        "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url, seen_on)"
        " VALUES (1, 'paid_post', 'eMAG', 'Paid post', 'https://www.tiktok.com/@andreea/video/1',"
        " '2026-12-12')"
    )
    before = len(_creators(conn, seeded.id))
    result = watchlist.watch_candidate(conn, seeded.id, 1)
    assert result is not None and result[1] == existing.id
    assert len(_creators(conn, seeded.id)) == before


def test_seed_import_of_the_watchlist_records_a_reason(
    conn: sqlite3.Connection, seeded: Organization, tmp_path: Path
) -> None:  # I4
    from scripts.seed_org import seed_demo_org
    from tests.test_seed_org import WATCHLIST_HEADER, copy_seed

    copy_seed(tmp_path)
    (tmp_path / "watchlist.csv").write_text(
        WATCHLIST_HEADER + "Outside Seed,,,,,@outsideseed,,\n", encoding="utf-8"
    )
    seed_demo_org(conn, tmp_path)
    row = conn.execute("SELECT id, org_id FROM creators WHERE name = 'Outside Seed'").fetchone()
    candidate = conn.execute(
        "SELECT id FROM watch_candidates WHERE creator_id = ?", (row["id"],)
    ).fetchone()
    assert candidate is not None
    got = watchlist.get_candidate(conn, row["org_id"], candidate["id"])
    assert got is not None and [r.source for r in got.reasons] == ["manual"]
    assert got.reasons[0].evidence_url == "https://www.tiktok.com/@outsideseed"


def test_a_name_starting_with_a_catalog_brand_is_a_creator(
    conn: sqlite3.Connection, seeded: Organization
) -> None:  # S1
    assert watchlist.is_non_creator(conn, seeded.id, "eMAG")
    assert not watchlist.is_non_creator(conn, seeded.id, "eMAG Fan Reviews")
    assert not watchlist.is_non_creator(conn, seeded.id, "Glovo Courier Diaries")


def test_a_brand_written_two_ways_is_one_reason(
    conn: sqlite3.Connection, seeded: Organization, tmp_path: Path
) -> None:  # S3
    rows = [
        {
            "platform": "tiktok",
            "handle": "dup",
            "brand": brand,
            "post_url": f"https://www.tiktok.com/@dup/video/{n}",
            "posted_at": f"2026-12-1{n}",
            "disclosure": "#ad",
        }
        for n, brand in enumerate(["Bolt", "bolt", "BOLT "], start=1)
    ]
    (tmp_path / "bolt.json").write_text(json.dumps(rows), encoding="utf-8")
    found, _ = watchlist.discovery_found(conn, seeded.id, tmp_path)
    for f in found:
        watchlist.record_found(conn, seeded.id, f, DAY)
    (candidate,) = watchlist.list_candidates(conn, seeded.id)
    assert len(candidate.reasons) == 1


def test_a_watched_creator_made_roster_frees_its_slot(
    conn: sqlite3.Connection, seeded: Organization, discovery_files: Path
) -> None:  # S4
    watchlist.discover(conn, seeded.id, None, DAY, 1)
    row = conn.execute("SELECT creator_id FROM watch_candidates WHERE status = 'watching'")
    creator_id = row.fetchone()["creator_id"]
    conn.execute("UPDATE creators SET is_roster = 1 WHERE id = ?", (creator_id,))
    conn.commit()
    result, _ = watchlist.discover(conn, seeded.id, None, DAY, 1)
    assert len(result.promoted_ids) == 1


def test_an_instagram_profile_url_is_a_handle(
    conn: sqlite3.Connection, seeded: Organization, tmp_path: Path
) -> None:  # S5
    base = {
        "platform": "instagram",
        "brand": "eMAG",
        "posted_at": "2026-12-10",
        "disclosure": "#ad",
    }
    rows = [
        {**base, "handle": "https://www.instagram.com/same/", "post_url": "https://i/1"},
        {**base, "handle": "@same", "post_url": "https://i/2"},
        {**base, "handle": "same", "post_url": "https://i/3"},
    ]
    (tmp_path / "ig.json").write_text(json.dumps(rows), encoding="utf-8")
    found, _ = watchlist.discovery_found(conn, seeded.id, tmp_path)
    assert {f.instagram_handle for f in found} == {"same"}
    for f in found:
        watchlist.record_found(conn, seeded.id, f, DAY)
    (candidate,) = watchlist.list_candidates(conn, seeded.id)
    assert candidate.name == "same"


@pytest.mark.parametrize("disclosure", ["none seen", "unclear", "n/a"])
def test_a_discovery_row_without_a_paid_signal_is_skipped(
    conn: sqlite3.Connection, seeded: Organization, tmp_path: Path, disclosure: str
) -> None:  # S7
    row = {
        "platform": "tiktok",
        "handle": "maybe",
        "brand": "eMAG",
        "post_url": "https://www.tiktok.com/@maybe/video/1",
        "posted_at": "2026-12-10",
        "disclosure": disclosure,
    }
    paid_row = {**row, "handle": "sure", "disclosure": "Paid partnership with eMAG"}
    (tmp_path / "d.json").write_text(json.dumps([row, paid_row]), encoding="utf-8")
    found, notes = watchlist.discovery_found(conn, seeded.id, tmp_path)
    assert [f.tiktok_handle for f in found] == ["@sure"]
    assert any("without a paid disclosure" in n for n in notes)
