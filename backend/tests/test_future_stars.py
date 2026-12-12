"""Future Stars (#96): momentum, ledger reasons, the brand-safety check and the stored run."""

import json
import sqlite3
from datetime import date, datetime, timedelta

from app.config import load_pricing
from app.models.schemas import CreatorCreate, Organization, Platform
from app.services.future_stars import (
    AdFriendlinessCheck,
    check_creator,
    compute_momentum,
    ledger_reasons,
    momentum_views,
)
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
    assert m.score == 0.6


def test_momentum_full_score() -> None:
    m = compute_momentum([200_000] * 5 + [100_000] * 5, 6.0, 0.02, CFG)
    assert m is not None and m.score == 1.0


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
    client = FakeClient([flags((party, "Prafuri", "drugs", "severe"))])
    [reason] = check_creator(conn, c, CFG, client) or []
    assert (reason.kind, reason.level) == ("content_flag", "no")
    assert (reason.post_url, reason.quote) == (party, "Prafuri")
    assert reason.text == "Drugs in a post"


def test_mild_flag_is_caution(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, party = captioned(conn, org)
    client = FakeClient([flags((party, "petrecere", "alcohol", "mild"))])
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
    good = flags((party, "Prafuri", "drugs", "severe"))
    client = FakeClient([bad, good])
    [reason] = check_creator(conn, c, CFG, client) or []
    assert len(client.calls) == 2 and reason.quote == "Prafuri"


def test_quote_from_another_post_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    c, clean, _ = captioned(conn, org)
    wrong_post = flags((clean, "Prafuri", "drugs", "severe"))
    client = FakeClient([wrong_post, wrong_post])
    assert check_creator(conn, c, CFG, client) is None


def test_url_not_shown_is_rejected(conn: sqlite3.Connection, org: Organization) -> None:
    c, _, _ = captioned(conn, org)
    unknown = flags(("https://www.tiktok.com/post/none", "Prafuri", "drugs", "severe"))
    assert check_creator(conn, c, CFG, FakeClient([unknown, unknown])) is None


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
    client = FakeClient([flags((party, "Prafuri", "drugs", "severe"))])
    first = check_creator(conn, c, CFG, client)
    assert check_creator(conn, c, CFG, client) == first
    assert len(client.calls) == 1


def test_no_numeric_fields_in_llm_schema() -> None:
    schema = json.dumps(AdFriendlinessCheck.model_json_schema())
    assert '"integer"' not in schema and '"number"' not in schema
