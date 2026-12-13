"""A creator's platforms, main platform and formats (#131, Part B)."""

import sqlite3

from app.graphs.inbound import (
    Candidate,
    CreatorAudit,
    asking_brand,
    assemble_offer,
    select_tier1,
)
from app.models.schemas import (
    CreatorCreate,
    Deliverable,
    FormatOption,
    Organization,
    ScoreParts,
)
from app.services.orgs import add_creator
from app.services.platforms import creator_formats, creator_platforms, main_platform
from tests.test_inbound_graph import (
    EXPANSION,
    NOW,
    TODAY,
    no_tier2,
    parsed,
    priced_creator,
)


def _with_handles(conn: sqlite3.Connection, org: Organization, name: str, **handles: str) -> int:
    return add_creator(conn, org.id, CreatorCreate.model_validate({"name": name, **handles}))[0].id


def _posts(conn: sqlite3.Connection, creator_id: int, platform: str, days: list[int]) -> None:
    """One post on `platform` per entry of `days`, posted that day of December 2026."""
    for day in days:
        conn.execute(
            "INSERT INTO content_items (creator_id, platform, external_id, url, posted_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                creator_id,
                platform,
                f"{platform}-{day}",
                f"https://example.com/{platform}/{day}",
                f"2026-12-{day:02d}T12:00:00",
            ),
        )
    conn.commit()


def _row(conn: sqlite3.Connection, creator_id: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()


def test_main_platform_is_where_most_of_the_last_ten_are(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _with_handles(conn, org, "Mixed", youtube_handle="@mixed", tiktok_handle="@mixed")
    _posts(conn, cid, "tiktok", [11, 12, 13, 14, 15, 16])
    _posts(conn, cid, "youtube", [17, 18, 19, 20])
    # Older posts beyond the newest 10 do not count, however many there are.
    _posts(conn, cid, "youtube", [1, 2, 3, 4, 5, 6, 7, 8])
    assert main_platform(conn, cid) == "tiktok"


def test_tie_goes_to_youtube(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _with_handles(conn, org, "Even", tiktok_handle="@even", youtube_handle="@even")
    _posts(conn, cid, "tiktok", [1, 3, 5, 7, 9])
    _posts(conn, cid, "youtube", [2, 4, 6, 8, 10])
    assert main_platform(conn, cid) == "youtube"


def test_no_posts_means_an_unknown_main_platform(
    conn: sqlite3.Connection, org: Organization
) -> None:
    both = _with_handles(conn, org, "Both", youtube_handle="@both", tiktok_handle="@both")
    nothing = _with_handles(conn, org, "Nothing")
    assert creator_platforms(_row(conn, both)) == ["youtube", "tiktok"]
    assert main_platform(conn, both) is None  # never guessed from the first handle
    assert main_platform(conn, nothing) is None
    assert creator_formats(["youtube", "tiktok"], None) == []


def test_main_platform_without_a_handle_is_unknown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _with_handles(conn, org, "NoInsta", tiktok_handle="@noinsta")
    _posts(conn, cid, "instagram", [1, 2, 3])
    assert main_platform(conn, cid) is None


def test_formats_are_not_offered_for_a_platform_without_a_handle() -> None:
    # Main platform instagram, but only a TikTok handle: no Reel or Story set to sell.
    assert creator_formats(["tiktok"], "instagram") == []


def test_formats_only_for_platforms_with_a_handle(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _with_handles(conn, org, "Tuber", youtube_channel_id="UC123")
    platforms = creator_platforms(_row(conn, cid))
    assert platforms == ["youtube"]
    _posts(conn, cid, "youtube", [1, 2, 3])
    assert creator_formats(platforms, main_platform(conn, cid)) == [
        FormatOption(format="youtube_integration", share=1.0),
        FormatOption(format="youtube_dedicated", share=2.0),
        FormatOption(format="youtube_short", share=0.25),
    ]
    # A TikTok creator's main format is full price; their other formats keep their share.
    assert creator_formats(["tiktok", "instagram"], "tiktok") == [
        FormatOption(format="tiktok_video", share=1.0),
        FormatOption(format="instagram_reel", share=0.5),
        FormatOption(format="instagram_story_set", share=0.25),
    ]


def test_built_offer_carries_the_default_package(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alpha = priced_creator(conn, org.id, "Alpha", 350_000, 10.0)  # €3,500
    conn.execute("UPDATE creators SET youtube_handle = '@alpha' WHERE id = ?", (alpha,))
    _posts(conn, alpha, "youtube", [1, 2, 3])
    conn.commit()
    audits = {alpha: CreatorAudit(alpha, "clean", [])}
    brief = parsed(budget_eur=5000)
    candidate = Candidate(alpha, "Alpha", 350_000, 10.0, 0.9, ScoreParts(engagement_momentum=0.9))
    tier1 = select_tier1([candidate], audits, 5000)
    asking = asking_brand(conn, org.id, brief, EXPANSION)

    offer = assemble_offer(
        conn, org.id, brief, EXPANSION, asking, tier1, audits, [], TODAY, NOW,
        tier2=no_tier2(tier1),
    )  # fmt: skip

    [creator] = offer.tier1.creators
    assert creator.price_eur == 3500.0
    assert creator.main_platform == "youtube"
    assert [f.format for f in creator.formats] == [
        "youtube_integration",
        "youtube_dedicated",
        "youtube_short",
    ]
    assert creator.deliverables == [
        Deliverable(
            format="youtube_integration", quantity=1, share=1.0, unit_eur=3500.0, total_eur=3500.0
        )
    ]
    assert offer.tier1.total_eur == 3500.0
