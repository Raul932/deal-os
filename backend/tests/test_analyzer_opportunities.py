"""#199: an analyzed ad becomes Radar campaigns and opportunities, the way a scan makes them."""

import sqlite3
from collections.abc import Callable
from datetime import date

import pytest
from pydantic import JsonValue

from app.graphs.radar import run_scan
from app.models.schemas import (
    AdBrand,
    AdEvidence,
    AdVerdict,
    AdVerdictKind,
    CreatorCreate,
    Opportunity,
    Organization,
)
from app.services.analyzer_opportunities import Refused, turn_into_opportunities
from app.services.cache import CacheMissError
from app.services.content import IngestedPost
from app.services.creator_pricing import org_pricing
from app.services.creators import watch_reasons_for
from app.services.llm import ModelClient
from app.services.orgs import add_creator, create_org
from app.services.radar import list_campaigns, list_opportunities
from app.services.url_analysis import Findings, Poster, save_analysis
from tests.test_llm import FakeClient
from tests.test_radar import TODAY
from tests.test_radar_graph import ANSWER, NoKey, seed_wolt_campaign


class CacheMiss:
    @property
    def model_id(self) -> str:
        return "cache-miss"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise CacheMissError("DEMO_MODE is on and the request is not in the cache")


URL = "https://www.youtube.com/watch?v=VzzTmE6OEL8"
MEDIA = "http://test/"


def llm() -> FakeClient:
    return FakeClient([ANSWER] * 10)


def post(posted_at: str | None = "2026-12-10T18:00:00Z", views: int = 50_000) -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id="VzzTmE6OEL8",
        url=URL,
        title="Vlog",
        posted_at=posted_at,
        views=views,
        comments_count=3,
    )


def speech(brand: str, in_catalog: bool = False) -> AdBrand:
    quote = f"le multumim {brand} pentru aceasta sponsorizare"
    return AdBrand(
        brand=brand,
        in_catalog=in_catalog,
        kind="disclosed",
        evidence=[AdEvidence(source="speech", quote=quote, timestamp_sec=199)],
    )


def analysis(
    conn: sqlite3.Connection,
    org: Organization,
    brands: list[AdBrand] | None = None,
    *,
    verdict: AdVerdictKind | None = "ad",
    on_roster: bool = False,
    poster: Poster | None | bool = True,
    the_post: IngestedPost | None = None,
    channel_id: str = "UC9",
    name: str = "Vlad",
) -> int:
    the_post = the_post or post()
    ad = None
    if verdict is not None:
        ad = AdVerdict(verdict=verdict, reason="r", brands=brands or [speech("Elfi")])
    who = Poster(name=name, channel_id=channel_id, post=the_post) if poster is True else None
    saved = save_analysis(
        conn,
        org.id,
        URL,
        Findings(post=the_post),
        None,
        None,
        MEDIA,
        ad=ad,
        on_roster=on_roster,
        poster=who,
    )
    return saved.id


def turn(
    conn: sqlite3.Connection,
    org: Organization,
    analysis_id: int,
    client: ModelClient | None = None,
) -> list[Opportunity]:
    return turn_into_opportunities(conn, org.id, analysis_id, TODAY, client or llm())


def counts(conn: sqlite3.Connection) -> tuple[int, int, int, int, int]:
    return tuple(
        conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("creators", "content_items", "brand_exposures", "campaigns", "opportunities")
    )  # type: ignore[return-value]


def test_a_catalog_brand_gives_same_brand_and_competitor_opportunities(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    opps = turn(conn, org, analysis(conn, org, [speech("Wolt", in_catalog=True)]))
    assert sorted((o.kind, o.brand) for o in opps) == [
        ("competitor", "Bolt Food"),
        ("competitor", "Glovo"),
        ("same_brand", "Wolt"),
    ]
    assert opps == sorted(opps, key=lambda o: -o.score)


def test_a_brand_outside_the_catalog_gives_only_same_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:
    [only] = turn(conn, org, analysis(conn, org))
    assert (only.kind, only.brand, only.campaign_brand) == ("same_brand", "Elfi", "Elfi")
    row = conn.execute(
        "SELECT category, in_catalog, detector, exposure_type, timestamp_sec, matched_text,"
        " evidence_url FROM brand_exposures"
    ).fetchone()
    assert (row["category"], row["in_catalog"], row["detector"]) == (
        "uncategorized",
        0,
        "analyzer_ad",
    )
    assert (row["exposure_type"], row["timestamp_sec"]) == ("paid_ad", 199)
    assert row["matched_text"] == "le multumim Elfi pentru aceasta sponsorizare"
    assert row["evidence_url"] == f"{URL}&t=199s"


def test_the_poster_becomes_a_watchlist_creator_with_a_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:
    turn(conn, org, analysis(conn, org))
    row = conn.execute("SELECT * FROM creators WHERE youtube_channel_id = 'UC9'").fetchone()
    assert (row["name"], row["is_roster"]) == ("Vlad", 0)
    [reason] = watch_reasons_for(conn, org.id, row["id"])
    assert reason.text == "Ad for Elfi found by the URL analyzer"
    assert (reason.evidence_url, reason.seen_on) == (URL, date(2026, 12, 10))


def test_a_name_clash_appends_the_platform(conn: sqlite3.Connection, org: Organization) -> None:
    other, _ = add_creator(conn, org.id, CreatorCreate(name="Vlad"))
    conn.execute(
        "UPDATE creators SET is_roster = 0, youtube_channel_id = 'UC-other' WHERE id = ?",
        (other.id,),
    )
    conn.commit()
    turn(conn, org, analysis(conn, org))
    names = [r["name"] for r in conn.execute("SELECT name FROM creators ORDER BY id")]
    assert names == ["Vlad", "Vlad · YouTube"]


def _creator_row(
    conn: sqlite3.Connection, org: Organization, name: str, channel: str, roster: int = 0
) -> int:
    made, _ = add_creator(conn, org.id, CreatorCreate(name=name))
    conn.execute(
        "UPDATE creators SET is_roster = ?, youtube_channel_id = ? WHERE id = ?",
        (roster, channel, made.id),
    )
    conn.commit()
    return made.id


def test_both_names_taken_picks_a_free_name_and_touches_no_row(  # review I2
    conn: sqlite3.Connection, org: Organization
) -> None:
    _creator_row(conn, org, "Vlad", "UC-a")
    _creator_row(conn, org, "Vlad · YouTube", "UC-b")
    before = conn.execute("SELECT id, name, youtube_channel_id FROM creators").fetchall()
    turn(conn, org, analysis(conn, org))
    rows = conn.execute("SELECT id, name, youtube_channel_id FROM creators ORDER BY id").fetchall()
    assert [tuple(r) for r in rows[:2]] == [tuple(r) for r in before]
    assert [(r["name"], r["youtube_channel_id"]) for r in rows[2:]] == [("Vlad · YouTube 2", "UC9")]


def test_a_roster_creator_with_the_suffixed_name_stays_on_the_roster(  # review I2
    conn: sqlite3.Connection, org: Organization
) -> None:
    _creator_row(conn, org, "Vlad", "UC-a")
    roster_id = _creator_row(conn, org, "Vlad · YouTube", "UC-r", roster=1)
    turn(conn, org, analysis(conn, org))
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (roster_id,)).fetchone()
    assert (row["is_roster"], row["youtube_channel_id"]) == (1, "UC-r")
    assert conn.execute("SELECT COUNT(*) FROM creators").fetchone()[0] == 3


def test_a_known_watchlist_creator_is_reused(conn: sqlite3.Connection, org: Organization) -> None:
    known, _ = add_creator(conn, org.id, CreatorCreate(name="Vlad V"))
    conn.execute(
        "UPDATE creators SET is_roster = 0, youtube_channel_id = 'UC9' WHERE id = ?", (known.id,)
    )
    conn.commit()
    [only] = turn(conn, org, analysis(conn, org))
    assert conn.execute("SELECT COUNT(*) FROM creators").fetchone()[0] == 1
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    assert [c.creator_id for c in campaign.creators] == [known.id]
    assert only.campaign_id == campaign.id


def test_a_second_click_writes_nothing_new(conn: sqlite3.Connection, org: Organization) -> None:
    analysis_id = analysis(conn, org, [speech("Elfi"), speech("Nike")])
    first = turn(conn, org, analysis_id)
    before = counts(conn)
    second = turn(conn, org, analysis_id)
    assert counts(conn) == before
    assert [o.id for o in second] == [o.id for o in first]
    assert conn.execute("SELECT COUNT(*) FROM watch_reasons").fetchone()[0] == 1


def test_the_rest_of_the_feed_is_kept(conn: sqlite3.Connection, org: Organization) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, llm())
    before = {o.id for o in list_opportunities(conn, org.id)}
    returned = turn(conn, org, analysis(conn, org))
    assert [o.brand for o in returned] == ["Elfi"]  # only this post's campaign
    after = list_opportunities(conn, org.id)
    assert before < {o.id for o in after}
    assert {o.brand for o in after} == {"Wolt", "Glovo", "Bolt Food", "Elfi"}


def test_an_existing_campaign_of_the_brand_keeps_its_id(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, llm())
    [wolt] = list_campaigns(conn, org.id, MEDIA)
    ids = {o.brand: o.id for o in list_opportunities(conn, org.id)}
    opps = turn(conn, org, analysis(conn, org, [speech("Wolt", in_catalog=True)]))
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    assert campaign.id == wolt.id
    assert sorted(c.name for c in campaign.creators) == ["Ana", "Bogdan", "Vlad"]
    assert {o.brand: o.id for o in opps} == ids


def test_a_full_scan_keeps_the_ids(conn: sqlite3.Connection, org: Organization) -> None:
    opps = turn(conn, org, analysis(conn, org))
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    run_scan(org.id, TODAY, llm())
    [again] = list_campaigns(conn, org.id, MEDIA)
    assert again.id == campaign.id
    assert [o.id for o in list_opportunities(conn, org.id)] == [o.id for o in opps]


def test_spend_comes_from_the_pricing_engine(conn: sqlite3.Connection, org: Organization) -> None:
    from app.graphs.radar import creator_spend

    turn(conn, org, analysis(conn, org))
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    cfg = org_pricing(conn, org.id)
    assert campaign.est_spend_eur == creator_spend(
        None, None, [50_000], cfg, category="uncategorized"
    )
    assert campaign.total_views == 50_000


def test_summary_failure_still_saves(conn: sqlite3.Connection, org: Organization) -> None:
    [only] = turn(conn, org, analysis(conn, org), NoKey())
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    assert only.brand == "Elfi"
    assert (campaign.angle_summary, campaign.key_messages) == ("", [])


def test_a_demo_cache_miss_in_the_summary_still_saves(  # review S2
    conn: sqlite3.Connection, org: Organization
) -> None:
    [only] = turn(conn, org, analysis(conn, org), CacheMiss())
    [campaign] = list_campaigns(conn, org.id, MEDIA)
    assert only.brand == "Elfi"
    assert (campaign.angle_summary, campaign.key_messages) == ("", [])


def _roster_channel(conn: sqlite3.Connection, org: Organization) -> int:
    mine, _ = add_creator(conn, org.id, CreatorCreate(name="Mara"))
    conn.execute("UPDATE creators SET youtube_channel_id = 'UC9' WHERE id = ?", (mine.id,))
    conn.commit()
    return analysis(conn, org)


REFUSALS: dict[str, Callable[[sqlite3.Connection, Organization], int]] = {
    "roster": lambda conn, org: analysis(conn, org, on_roster=True),
    "not_ad": lambda conn, org: analysis(conn, org, verdict="not_ad"),
    "no_verdict": lambda conn, org: analysis(conn, org, verdict=None),
    "no_poster": lambda conn, org: analysis(conn, org, poster=False),
    "no_date": lambda conn, org: analysis(conn, org, the_post=post(posted_at=None)),
    "too_old": lambda conn, org: analysis(conn, org, the_post=post("2026-08-01T12:00:00Z")),
    "roster_channel": _roster_channel,
}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_refusals_write_nothing(conn: sqlite3.Connection, org: Organization, case: str) -> None:
    analysis_id = REFUSALS[case](conn, org)
    before = counts(conn)
    with pytest.raises(Refused):
        turn(conn, org, analysis_id)
    assert counts(conn) == before


def test_a_missing_poster_asks_to_analyze_again(
    conn: sqlite3.Connection, org: Organization
) -> None:
    with pytest.raises(Refused, match="Analyze the link again"):
        turn(conn, org, analysis(conn, org, poster=False))


def test_other_orgs_analysis_is_a_lookup_error(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other")
    with pytest.raises(LookupError):
        turn_into_opportunities(conn, other.id, analysis(conn, org), TODAY, llm())
