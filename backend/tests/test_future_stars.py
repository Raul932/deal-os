"""Future Stars (#96): momentum, ledger reasons, the brand-safety check and the stored run."""

import json
import sqlite3
from datetime import date, datetime, timedelta

from app.config import load_pricing
from app.models.schemas import CreatorCreate, FutureStar, FutureStars, Organization, Platform
from app.services.cache import JsonValue
from app.services.creators import creator_summary, posts_per_week
from app.services.future_stars import (
    AdFriendlinessCheck,
    check_creator,
    compute_momentum,
    ledger_reasons,
    load_future_stars,
    momentum_views,
    run_future_stars,
)
from app.services.llm import LlmError
from app.services.orgs import add_creator, create_org
from tests.test_inbound import add_exposure
from tests.test_llm import FakeClient

CFG = load_pricing().future_stars
TODAY = date(2026, 12, 12)
_items = 0


def outside(conn: sqlite3.Connection, org: Organization, name: str, roster: bool = False) -> int:
    return add_creator(conn, org.id, CreatorCreate(name=name, is_roster=roster))[0].id


def add_item(
    conn: sqlite3.Connection,
    creator_id: int,
    platform: Platform,
    day: date | None,
    views: int | None,
    caption: str | None = None,
    comments: int | None = None,
) -> str:
    """One post at noon of `day`; returns its URL."""
    global _items
    _items += 1
    url = f"https://www.{platform}.com/post/{_items}"
    posted_at = None if day is None else datetime(day.year, day.month, day.day, 12).isoformat()
    conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, caption, posted_at,"
        " views, comments_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (creator_id, platform, f"x{_items}", url, caption, posted_at, views, comments),
    )
    conn.commit()
    return url


def add_series(
    conn: sqlite3.Connection, creator_id: int, views: list[int], platform: Platform = "tiktok"
) -> None:
    """`views` newest first, one post a day from 5 days ago backwards."""
    for offset, v in enumerate(views):
        add_item(conn, creator_id, platform, TODAY - timedelta(days=5 + offset), v)


# --- Momentum -------------------------------------------------------------------------


def test_momentum_hand_calculation() -> None:
    m = compute_momentum([200_000] * 5 + [100_000] * 5, None, None, CFG)
    assert m is not None
    assert m.growth_pct == 100.0
    assert (m.newest_median_views, m.previous_median_views) == (200_000, 100_000)
    assert m.score == 0.5  # growth 1.0 of a cap of 2.0; cadence and engagement unknown
    assert m.unknown == ["cadence", "engagement"]


def test_momentum_full_score() -> None:
    m = compute_momentum([300_000] * 5 + [100_000] * 5, 6.0, 0.02, CFG)
    assert m is not None and m.score == 1.0 and m.unknown == []


def test_momentum_score_is_clamped_to_unit_range() -> None:
    viral = compute_momentum([500_000] * 5 + [10_000] * 5, 99.0, 5.0, CFG)
    assert viral is not None and viral.score == 1.0 and viral.growth_pct == 4900.0
    falling = compute_momentum([10_000] * 5 + [100_000] * 5, 0.0, 0.0, CFG)
    assert falling is not None and falling.score == 0.0 and falling.growth_pct == -90.0


def test_unknown_parts_are_left_out_not_zero() -> None:
    views = [200_000] * 5 + [100_000] * 5
    known = compute_momentum(views, 3.0, 0.01, CFG)
    no_comments = compute_momentum(views, 3.0, None, CFG)
    assert known is not None and no_comments is not None
    assert known.score == 0.7 and known.unknown == []
    # (0.6 * 0.5 + 0.2 * 1) / 0.8: the missing engagement does not pull the score down.
    assert no_comments.score == 0.625 and no_comments.unknown == ["engagement"]
    assert no_comments.comments_to_views is None


def test_fewer_than_min_posts_is_none() -> None:
    assert compute_momentum([100] * 9, None, None, CFG) is None


def test_previous_median_zero_is_none() -> None:
    assert compute_momentum([10] * 5 + [0] * 5, None, None, CFG) is None


def test_momentum_views_skips_fresh_and_viewless_posts(
    conn: sqlite3.Connection, org: Organization
) -> None:
    c = outside(conn, org, "Ana")
    add_item(conn, c, "tiktok", TODAY - timedelta(days=1), 999)
    add_item(conn, c, "tiktok", TODAY - timedelta(days=4), None)
    add_item(conn, c, "tiktok", None, 777)
    add_series(conn, c, [300, 200, 100])
    assert momentum_views(conn, c, TODAY, CFG) == ("tiktok", [300, 200, 100])


def test_momentum_views_uses_main_platform(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_series(conn, c, list(range(1200, 0, -100)))
    add_series(conn, c, [5_000_000] * 3, platform="youtube")
    platform, views = momentum_views(conn, c, TODAY, CFG)
    assert platform == "tiktok" and len(views) == 12


def test_momentum_views_none_without_posts(conn: sqlite3.Connection, org: Organization) -> None:
    assert momentum_views(conn, outside(conn, org, "Ana"), TODAY, CFG) == (None, [])


# --- Ledger reasons -------------------------------------------------------------------


def days_ago(days: int) -> datetime:
    return datetime(2026, 12, 12, 12) - timedelta(days=days)


def test_hard_safety_risk_is_no(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    eid = add_exposure(conn, c, "-", "drugs", "safety_risk", days_ago(10), confidence=0.9)
    conn.execute("UPDATE brand_exposures SET matched_text = 'iarba' WHERE id = ?", (eid,))
    against, favour = ledger_reasons(conn, org.id, c, TODAY, CFG)
    [reason] = against
    assert (reason.kind, reason.level, reason.exposure_id) == ("safety_risk", "no", eid)
    assert reason.post_url is not None and reason.quote == "iarba"
    assert reason.text == "Safety risk (drugs) in a post 10 days ago"
    assert favour == []


def test_low_safety_risk_is_caution(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_exposure(conn, c, "-", "drugs", "safety_risk", days_ago(10), confidence=0.5)
    [reason] = ledger_reasons(conn, org.id, c, TODAY, CFG)[0]
    assert reason.level == "caution"


def test_old_safety_risk_ignored(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_exposure(conn, c, "-", "drugs", "safety_risk", days_ago(200), confidence=0.9)
    assert ledger_reasons(conn, org.id, c, TODAY, CFG) == ([], [])


def test_paid_betting_is_caution(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    eid = add_exposure(conn, c, "Superbet", "betting", "paid_ad", days_ago(34))
    [reason] = ledger_reasons(conn, org.id, c, TODAY, CFG)[0]
    assert (reason.kind, reason.level, reason.brand) == ("restricted_paid", "caution", "Superbet")
    assert reason.exposure_id == eid and reason.post_url is not None
    assert reason.text == "Paid Superbet post (betting) 34 days ago"


def test_paid_brands_in_favour_once_per_brand(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_exposure(conn, c, "Vodafone", "telecom", "paid_ad", days_ago(300))
    newest = add_exposure(conn, c, "Vodafone", "telecom", "paid_ad", days_ago(20))
    against, favour = ledger_reasons(conn, org.id, c, TODAY, CFG)
    assert against == []
    [reason] = favour
    assert (reason.kind, reason.level, reason.brand) == ("paid_brand", "favour", "Vodafone")
    assert reason.exposure_id == newest and reason.text == "Already paid by Vodafone"


def test_paid_spirits_is_caution_not_in_favour(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_exposure(conn, c, "Finlandia", "spirits", "paid_ad", days_ago(20))
    add_exposure(conn, c, "Marlboro", "tobacco", "paid_ad", days_ago(20))
    against, favour = ledger_reasons(conn, org.id, c, TODAY, CFG)
    assert {(r.kind, r.brand) for r in against} == {
        ("restricted_paid", "Finlandia"),
        ("restricted_paid", "Marlboro"),
    }
    assert favour == []


def test_ledger_reasons_are_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_exposure(conn, c, "Superbet", "betting", "paid_ad", days_ago(3))
    other = create_org(conn, "Other Org")
    assert ledger_reasons(conn, other.id, c, TODAY, CFG) == ([], [])


# --- Brand-safety model check ---------------------------------------------------------


def flags(*items: tuple[str, str, str, str]) -> str:
    """A model answer: (post_url, quote, kind, severity) per flag."""
    return json.dumps(
        {"flags": [{"post_url": u, "quote": q, "kind": k, "severity": s} for u, q, k, s in items]}
    )


def captioned(conn: sqlite3.Connection, org: Organization) -> tuple[int, str, str]:
    """A creator with a clean post and a post about a party; returns (id, clean, party)."""
    c = outside(conn, org, "Ana")
    clean = add_item(conn, c, "tiktok", TODAY - timedelta(days=9), 100, "Reteta de clatite")
    party = add_item(
        conn, c, "tiktok", TODAY - timedelta(days=8), 100, "Am adus  Prafuri\nde la petrecere"
    )
    return c, clean, party


def test_flag_with_quote_becomes_reason(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    client = FakeClient([flags((party, "Am adus Prafuri", "drugs", "severe"))])
    [reason] = check_creator(conn, c, CFG, client) or []
    assert (reason.kind, reason.level) == ("content_flag", "no")
    assert (reason.post_url, reason.quote) == (party, "Am adus Prafuri")
    assert reason.text == "Drugs in a post"


def test_mild_flag_is_caution(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    client = FakeClient([flags((party, "de la petrecere", "alcohol", "mild"))])
    [reason] = check_creator(conn, c, CFG, client) or []
    assert reason.level == "caution"


def test_quote_matches_ignoring_case_and_whitespace(
    conn: sqlite3.Connection, org: Organization
) -> None:
    c, _, party = captioned(conn, org)
    client = FakeClient([flags((party, "am adus prafuri de la", "drugs", "severe"))])
    assert len(check_creator(conn, c, CFG, client) or []) == 1
    assert len(client.calls) == 1


def test_quote_not_in_text_is_rejected_and_retried(
    conn: sqlite3.Connection, org: Organization
) -> None:
    c, _, party = captioned(conn, org)
    bad = flags((party, "cocaina", "drugs", "severe"))
    good = flags((party, "Am adus Prafuri", "drugs", "severe"))
    client = FakeClient([bad, good])
    [reason] = check_creator(conn, c, CFG, client) or []
    assert len(client.calls) == 2 and reason.quote == "Am adus Prafuri"


def test_quote_from_another_post_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    c, clean, _ = captioned(conn, org)
    wrong_post = flags((clean, "Am adus Prafuri", "drugs", "severe"))
    client = FakeClient([wrong_post, wrong_post])
    assert check_creator(conn, c, CFG, client) is None


def test_url_not_shown_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, _ = captioned(conn, org)
    unknown = flags(("https://www.tiktok.com/post/none", "Am adus Prafuri", "drugs", "severe"))
    assert check_creator(conn, c, CFG, FakeClient([unknown, unknown])) is None


def test_quote_matches_cedilla_and_comma_below_and_nfd(
    conn: sqlite3.Connection, org: Organization
) -> None:
    c = outside(conn, org, "Ana")
    cedilla = add_item(
        conn, c, "tiktok", TODAY - timedelta(days=9), 100, "Am \u015fi prafuri \u0163ara"
    )
    for quote in (
        "Am \u0219i prafuri \u021bara",  # comma below
        "Am \u015fi prafuri \u0163ara",  # cedilla
        "Am s\u0326i prafuri t\u0326ara",  # NFD comma below
    ):
        client = FakeClient([flags((cedilla, quote, "drugs", "severe"))])
        assert len(check_creator(conn, c, CFG, client) or []) == 1, quote


def test_short_quote_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    short = flags((party, "de", "drugs", "severe"))
    assert check_creator(conn, c, CFG, FakeClient([short, short])) is None


def test_quote_must_match_on_word_boundaries(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    partial = flags((party, "adus Prafuri de la petrec", "drugs", "severe"))
    assert check_creator(conn, c, CFG, FakeClient([partial, partial])) is None


def test_llm_error_leaves_creator_unchecked(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, _ = captioned(conn, org)

    class RateLimited(FakeClient):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            raise LlmError("Gemini rate limit: try again in a minute")

    assert check_creator(conn, c, CFG, RateLimited([])) is None


def test_clean_creator_has_no_reasons(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, _ = captioned(conn, org)
    assert check_creator(conn, c, CFG, FakeClient([flags()])) == []


def test_creator_without_text_makes_no_call(conn: sqlite3.Connection, org: Organization) -> None:
    c = outside(conn, org, "Ana")
    add_item(conn, c, "tiktok", TODAY - timedelta(days=9), 100)
    client = FakeClient([])
    assert check_creator(conn, c, CFG, client) == [] and client.calls == []


def test_second_check_is_a_cache_hit(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    client = FakeClient([flags((party, "Am adus Prafuri", "drugs", "severe"))])
    first = check_creator(conn, c, CFG, client)
    assert check_creator(conn, c, CFG, client) == first
    assert len(client.calls) == 1


def test_no_numeric_fields_in_llm_schema() -> None:
    schema = json.dumps(AdFriendlinessCheck.model_json_schema())
    assert '"integer"' not in schema and '"number"' not in schema


# --- The run --------------------------------------------------------------------------

NOW = datetime(2026, 12, 12, 9, 30)
RISING = [200_000] * 5 + [100_000] * 5
STEADY = [110_000] * 5 + [100_000] * 5


def ranked(conn: sqlite3.Connection, org: Organization, name: str, views: list[int]) -> int:
    """An outside creator with `views` (newest first) on TikTok, the newest post captioned."""
    c = outside(conn, org, name)
    add_series(conn, c, views)
    conn.execute(
        "UPDATE content_items SET caption = ? WHERE id ="
        " (SELECT id FROM content_items WHERE creator_id = ? ORDER BY posted_at DESC LIMIT 1)",
        (f"Vlog cu {name} si prafuri", c),
    )
    conn.commit()
    return c


def newest_url(conn: sqlite3.Connection, creator_id: int) -> str:
    row = conn.execute(
        "SELECT url FROM content_items WHERE creator_id = ? ORDER BY posted_at DESC LIMIT 1",
        (creator_id,),
    ).fetchone()
    return str(row["url"])


def names(stars: list[FutureStar]) -> list[str]:
    return [s.creator.name for s in stars]


def run(conn: sqlite3.Connection, org: Organization, client: FakeClient, **cfg: int) -> FutureStars:
    return run_future_stars(conn, org.id, TODAY, NOW, client, CFG.model_copy(update=cfg))


def test_flagged_top_momentum_creator_is_never_recommended(
    conn: sqlite3.Connection, org: Organization
) -> None:
    a = ranked(conn, org, "Ana", RISING)
    b = ranked(conn, org, "Bia", STEADY)
    client = FakeClient(
        [flags((newest_url(conn, a), "Vlog cu Ana si prafuri", "drugs", "severe")), flags()]
    )
    result = run(conn, org, client)
    assert names(result.recommended) == ["Bia"]
    [held] = result.not_recommended
    assert held.creator.name == "Ana" and held.rating == "no"
    assert (held.reasons[0].post_url, held.reasons[0].quote) == (
        newest_url(conn, a),
        "Vlog cu Ana si prafuri",
    )
    assert result.recommended[0].rating == "yes" and b == result.recommended[0].creator.id


def test_fewer_than_ten_posts_listed_as_not_enough_data(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ranked(conn, org, "Ana", [100] * 9)
    result = run(conn, org, FakeClient([]))
    [entry] = result.not_enough_data
    assert (entry.creator.name, entry.posts_count, entry.needed) == ("Ana", 9, 10)
    assert entry.reason == "too_few_posts"
    assert result.recommended == [] and result.not_recommended == []


def test_roster_creators_never_listed(conn: sqlite3.Connection, org: Organization) -> None:
    star = outside(conn, org, "Roster Star", roster=True)
    add_series(conn, star, RISING)
    roster_few = outside(conn, org, "Roster Few", roster=True)
    add_series(conn, roster_few, [100] * 3)
    result = run(conn, org, FakeClient([]))
    assert result.recommended == result.not_recommended == result.not_enough_data == []


def test_creators_past_the_cap_are_caution_not_checked(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ranked(conn, org, "Ana", RISING)
    ranked(conn, org, "Bia", STEADY)
    client = FakeClient([flags()])
    result = run(conn, org, client, max_llm_creators=1)
    first, second = result.recommended
    assert (first.creator.name, first.rating, first.model_checked) == ("Ana", "yes", True)
    assert (second.creator.name, second.rating, second.model_checked) == ("Bia", "caution", False)
    assert [r.kind for r in second.reasons] == ["not_checked"]
    assert len(client.calls) == 1


def test_rate_limit_for_one_creator_still_stores_the_run(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ranked(conn, org, "Ana", RISING)
    ranked(conn, org, "Bia", STEADY)

    class SecondRateLimited(FakeClient):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            if self.calls:
                raise LlmError("Gemini rate limit: try again in a minute")
            return super().generate(system, user, schema)

    result = run(conn, org, SecondRateLimited([flags()]))
    ana, bia = result.recommended
    assert (ana.model_checked, bia.model_checked, bia.rating) == (True, False, "caution")
    assert load_future_stars(conn, org.id) == result


def test_previous_median_zero_is_not_enough_data_with_its_own_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ranked(conn, org, "Ana", [10] * 5 + [0] * 7)
    [entry] = run(conn, org, FakeClient([])).not_enough_data
    assert (entry.posts_count, entry.needed, entry.reason) == (12, 10, "no_baseline_views")


def test_failed_check_is_caution_not_checked(conn: sqlite3.Connection, org: Organization) -> None:
    ranked(conn, org, "Ana", RISING)
    bad = flags(("https://www.tiktok.com/post/none", "x", "drugs", "severe"))
    [star] = run(conn, org, FakeClient([bad, bad])).recommended
    assert (star.rating, star.model_checked) == ("caution", False)


def test_numbers_match_deterministic_momentum(conn: sqlite3.Connection, org: Organization) -> None:
    ids = [ranked(conn, org, "Ana", RISING), ranked(conn, org, "Bia", STEADY)]
    conn.execute("UPDATE creators SET comments_to_views = 0.004 WHERE id = ?", (ids[0],))
    conn.commit()
    result = run(conn, org, FakeClient([flags(), flags()]))
    for star in result.recommended:
        _, views = momentum_views(conn, star.creator.id, TODAY, CFG)
        ctv = creator_summary(conn, star.creator.id, TODAY).comments_to_views
        expected = compute_momentum(views, posts_per_week(conn, star.creator.id), ctv, CFG)
        assert star.momentum == expected
    assert names(result.recommended) == ["Ana", "Bia"]


def test_second_run_makes_no_llm_call(conn: sqlite3.Connection, org: Organization) -> None:
    a = ranked(conn, org, "Ana", RISING)
    ranked(conn, org, "Bia", STEADY)
    client = FakeClient(
        [flags((newest_url(conn, a), "Vlog cu Ana si prafuri", "drugs", "mild")), flags()]
    )
    first = run(conn, org, client)
    second = run(conn, org, client)
    assert len(client.calls) == 2
    assert first.recommended == second.recommended
    assert first.not_recommended == second.not_recommended


def test_run_is_stored_and_replaced(conn: sqlite3.Connection, org: Organization) -> None:
    empty = load_future_stars(conn, org.id)
    assert empty.ran_at is None and empty.recommended == empty.not_enough_data == []
    ranked(conn, org, "Ana", [100] * 9)
    run(conn, org, FakeClient([]))
    ranked(conn, org, "Bia", RISING)
    last = run(conn, org, FakeClient([flags()]))
    assert load_future_stars(conn, org.id) == last
    assert names(last.recommended) == ["Bia"] and last.ran_at is not None


def test_runs_are_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    ranked(conn, org, "Ana", RISING)
    run(conn, org, FakeClient([flags()]))
    other = create_org(conn, "Other Org")
    assert load_future_stars(conn, other.id) == FutureStars()
    assert run_future_stars(conn, other.id, TODAY, NOW, FakeClient([]), CFG) == FutureStars(
        ran_at=NOW
    )


def test_dismissed_watch_candidate_is_out_of_future_stars(
    conn: sqlite3.Connection, org: Organization
) -> None:  # PR 110, S6
    ana = ranked(conn, org, "Ana", RISING)
    bia = ranked(conn, org, "Bia", RISING)
    for creator_id in (ana, bia):
        conn.execute(
            "INSERT INTO watch_candidates (org_id, name, platform, status, creator_id,"
            " first_seen, last_seen) VALUES (?, 'x', 'tiktok', ?, ?, '2026-12-12', '2026-12-12')",
            (org.id, "dismissed" if creator_id == ana else "watching", creator_id),
        )
    conn.commit()
    result = run(conn, org, FakeClient([flags()]))
    assert names(result.recommended) == ["Bia"]
    assert "Ana" not in names(result.not_recommended)
