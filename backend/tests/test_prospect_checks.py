import json
import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.config import FutureStarsProfileCheck, data_dir, load_pricing
from app.models.schemas import CheckImport, Organization, Prospect
from app.services.orgs import create_org
from app.services.prospect_checks import (
    CheckFacts,
    CheckPost,
    checks_dir,
    import_checks,
    judge,
    load_check,
    posted_ago_to_date,
    results_dir,
    tiktok_posted_on,
    write_queue,
)
from app.services.prospects import ProspectFound, list_prospects, record_prospect, set_status
from tests.test_prospects import DAY, found

CHECKED_AT = datetime(2026, 12, 13, 9, 30, tzinfo=UTC)
CFG = FutureStarsProfileCheck(
    queue_size=10,
    followers_tolerance=0.25,
    min_posts_30d=3,
    posts_window_days=30,
    min_views_ratio=0.05,
)


def post(days_ago: int | None = 1, views: int | None = 4000, n: int = 0) -> CheckPost:
    posted = None if days_ago is None else CHECKED_AT.date() - timedelta(days=days_ago)
    return CheckPost(
        url=f"https://www.tiktok.com/@ana/video/{n}", posted_at=posted, views=views, paid_label=None
    )


def facts(**over: Any) -> CheckFacts:
    clean = CheckFacts(
        checked_at=CHECKED_AT,
        found=True,
        private=False,
        followers=40000,
        account_kind="person",
        account_kind_reason="Talks to the camera in her own videos.",
        romanian=True,
        romanian_reason="Speaks Romanian in the videos.",
        content_style="talks",
        content_style_reason="Talks to the camera about her day.",
        ad_risks=(),
        ad_risks_reason="Clean language and everyday topics.",
        posts=tuple(post(days_ago=i + 1, n=i) for i in range(12)),
        screenshot_url=None,
    )
    return replace(clean, **over)


def one_reason_with(reasons: list[str], *parts: str) -> bool:
    return any(all(p in r for p in parts) for r in reasons)


def test_profile_check_config_parses() -> None:
    check = load_pricing().future_stars.profile_check
    assert check == CFG


def test_clean_case_confirmed() -> None:
    result = judge(facts(), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.reasons == []
    assert result.followers_seen == 40000
    assert result.posts_30d == 12
    assert result.median_views == 4000
    assert result.views_ratio == pytest.approx(0.1)
    assert result.checked_at == CHECKED_AT
    assert result.account_kind == "person"


def test_not_found_rejected() -> None:
    result = judge(facts(found=False, followers=None, posts=()), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "not found")


def test_private_rejected() -> None:
    result = judge(facts(private=True), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "private")


@pytest.mark.parametrize("kind", ["brand", "fan_page", "repost_page"])
def test_brand_fan_repost_rejected(kind: str) -> None:
    result = judge(facts(account_kind=kind), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, kind.replace("_", " "))


def test_not_romanian_rejected() -> None:
    result = judge(facts(romanian=False), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "Romanian")


def test_unclear_kind_doubtful() -> None:
    result = judge(facts(account_kind="unclear"), 40000, CFG)
    assert result.verdict == "doubtful"
    assert one_reason_with(result.reasons, "unclear")


def test_null_kind_doubtful() -> None:
    result = judge(facts(account_kind=None), 40000, CFG)
    assert result.verdict == "doubtful"
    assert one_reason_with(result.reasons, "unclear")


def test_saw_too_little_doubtful() -> None:
    result = judge(facts(romanian=None, posts=()), 40000, CFG)
    assert result.verdict == "doubtful"
    assert "The check saw too little: probably a login wall" in result.reasons


def test_followers_off_by_more_than_25pct_doubtful() -> None:
    off = judge(facts(followers=30000), 41000, CFG)
    assert off.verdict == "doubtful"
    assert one_reason_with(off.reasons, "30,000", "41,000", "27%")
    near = judge(facts(followers=31000), 40000, CFG)
    assert near.verdict == "confirmed"


def test_few_recent_posts_doubtful() -> None:
    posts = (post(1, n=0), post(5, n=1)) + tuple(post(40 + i, n=2 + i) for i in range(10))
    result = judge(facts(posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.posts_30d == 2
    assert "12 posts seen, 2 in the last 30 days (needs 3)" in result.reasons


def test_low_views_ratio_doubtful() -> None:
    posts = tuple(post(i + 1, views=1500, n=i) for i in range(12))
    result = judge(facts(posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.median_views == 1500
    assert result.views_ratio == 0.0375
    assert one_reason_with(result.reasons, "1,500", "40,000", "3.8%", "5%")


def test_nulls_skip_rules() -> None:
    no_stored = judge(facts(followers=10000), None, CFG)
    assert no_stored.verdict == "confirmed"

    undated = tuple(post(None, n=i) for i in range(12))
    result = judge(facts(posts=undated), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.posts_30d is None

    no_views = tuple(post(i + 1, views=None, n=i) for i in range(12))
    result = judge(facts(posts=no_views), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.median_views is None
    assert result.views_ratio is None


def test_ratio_uses_stored_when_seen_is_null() -> None:
    posts = tuple(post(i + 1, views=1500, n=i) for i in range(12))
    result = judge(facts(followers=None, posts=posts), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.views_ratio == 0.0375
    assert result.followers_seen is None


def test_no_follower_count_skips_ratio() -> None:
    result = judge(facts(followers=None), None, CFG)
    assert result.verdict == "confirmed"
    assert result.views_ratio is None
    assert result.median_views == 4000


def test_rejected_wins_over_doubtful() -> None:
    posts = (post(1, n=0),) + tuple(post(40 + i, n=1 + i) for i in range(11))
    result = judge(facts(private=True, posts=posts), 40000, CFG)
    assert result.verdict == "rejected"
    assert one_reason_with(result.reasons, "private")
    assert "12 posts seen, 1 in the last 30 days (needs 3)" in result.reasons


def test_window_counts_from_checked_at() -> None:
    edge = (post(30, n=0), post(1, n=1), post(2, n=2))
    assert judge(facts(posts=edge), 40000, CFG).posts_30d == 3
    outside = (post(31, n=0), post(1, n=1), post(2, n=2))
    result = judge(facts(posts=outside), 40000, CFG)
    assert result.posts_30d == 2
    assert result.verdict == "doubtful"


def test_reasons_carry_fields_through() -> None:
    result = judge(facts(screenshot_url="/media/prospect_checks/tiktok-ana.png"), 40000, CFG)
    assert result.screenshot_url == "/media/prospect_checks/tiktok-ana.png"
    assert result.account_kind_reason == "Talks to the camera in her own videos."
    assert result.romanian_reason == "Speaks Romanian in the videos."


def test_personal_content_rejected() -> None:
    result = judge(facts(content_style="personal"), 40000, CFG)
    assert result.verdict == "rejected"
    assert "Posts personal photos and clips, not content a brand pays for" in result.reasons


def test_edits_content_rejected() -> None:
    result = judge(facts(content_style="edits"), 40000, CFG)
    assert result.verdict == "rejected"
    assert "Posts edits set to music, with no voice of its own" in result.reasons


def test_content_style_not_checked_doubtful() -> None:
    result = judge(facts(content_style=None, content_style_reason=None), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.reasons == ["Content style not checked yet"]


def test_content_style_unclear_doubtful() -> None:
    result = judge(facts(content_style="unclear"), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.reasons == ["Content style unclear: not sure the creator talks or performs"]


@pytest.mark.parametrize("style", ["talks", "performs"])
def test_talks_or_performs_confirmed(style: str) -> None:
    result = judge(facts(content_style=style, content_style_reason="Why."), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.reasons == []
    assert result.content_style == style
    assert result.content_style_reason == "Why."


def test_content_style_skipped_when_not_found() -> None:
    result = judge(facts(found=False, content_style=None, posts=()), 40000, CFG)
    assert result.reasons == ["Profile not found"]


def test_ad_risks_rejected() -> None:
    result = judge(facts(ad_risks=("profanity", "alcohol_tobacco", "dangerous")), 40000, CFG)
    assert result.verdict == "rejected"
    assert result.reasons == ["Not ad-friendly: profanity, alcohol or tobacco, dangerous stunts"]
    assert result.ad_risks == ["profanity", "alcohol_tobacco", "dangerous"]


def test_every_ad_risk_has_a_readable_word() -> None:
    risks = (
        "profanity", "sexual", "violence", "drugs", "alcohol_tobacco",
        "gambling", "politics", "hate", "dangerous", "shock",
    )  # fmt: skip
    result = judge(facts(ad_risks=risks), 40000, CFG)
    assert result.reasons == [
        "Not ad-friendly: profanity, sexual content, violence, drugs, alcohol or tobacco,"
        " gambling, politics, hate, dangerous stunts, shock content"
    ]


def test_ad_risks_not_checked_doubtful() -> None:
    result = judge(facts(ad_risks=None, ad_risks_reason=None), 40000, CFG)
    assert result.verdict == "doubtful"
    assert result.reasons == ["Ad-friendliness not checked yet"]
    assert result.ad_risks is None


def test_no_ad_risks_with_talks_confirmed() -> None:
    result = judge(facts(ad_risks=(), content_style="talks"), 40000, CFG)
    assert result.verdict == "confirmed"
    assert result.ad_risks == []
    assert result.ad_risks_reason == "Clean language and everyday topics."


# --- Queue, import and the verdict on prospects --------------------------------------------

NOW = datetime(2026, 12, 13, 8, 0, tzinfo=UTC)
FS = load_pricing().future_stars


def screens(org: Organization) -> Path:
    path = checks_dir(org.id) / "screens"
    path.mkdir(parents=True, exist_ok=True)
    return path


def add(conn: sqlite3.Connection, org: Organization, handle: str) -> int:
    record_prospect(conn, org.id, found(handle, url=f"https://www.tiktok.com/{handle}/video/1"))
    row = conn.execute(
        "SELECT id FROM star_prospects WHERE org_id = ? AND tiktok_handle = ?", (org.id, handle)
    ).fetchone()
    return int(row["id"])


def check_file(org: Organization, prospect_id: int, handle: str = "ana", **over: Any) -> Path:
    """A clean check file (Confirmed against 42,000 stored followers) for `prospect_id`."""
    day = CHECKED_AT.date()
    body: dict[str, Any] = {
        "prospectId": prospect_id,
        "platform": "tiktok",
        "handle": handle,
        "profileUrl": f"https://www.tiktok.com/@{handle}",
        "checkedAt": CHECKED_AT.isoformat(),
        "found": True,
        "private": False,
        "followers": 42000,
        "accountKind": "person",
        "accountKindReason": "Talks to the camera in her own videos.",
        "romanian": True,
        "romanianReason": "Speaks Romanian in the videos.",
        "contentStyle": "talks",
        "contentStyleReason": "Talks to the camera about her day.",
        "adRisks": [],
        "adRisksReason": "Clean language and everyday topics.",
        "posts": [
            {
                "url": f"https://www.tiktok.com/@{handle}/video/{i}",
                "postedAt": (day - timedelta(days=i + 1)).isoformat(),
                "views": 4000,
                "paidLabel": False,
            }
            for i in range(12)
        ],
        "screenshot": f"tiktok-{handle}.png",
    }
    body.update(over)
    folder = results_dir(org.id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"tiktok-{handle.lower()}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def prospect(conn: sqlite3.Connection, org: Organization, prospect_id: int, **kw: Any) -> Prospect:
    [p] = [p for p in list_prospects(conn, org.id, **kw) if p.id == prospect_id]
    return p


def test_queue_takes_first_10_unchecked_in_list_order(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = [add(conn, org, f"@p{i}") for i in range(12)]
    set_status(conn, org.id, ids[11], "dismissed")
    check_file(org, ids[10], "p10")
    assert import_checks(conn, org.id).loaded == 1
    expected = [p.id for p in list_prospects(conn, org.id) if p.id not in {ids[10], ids[11]}][:10]

    queue = write_queue(conn, org.id, NOW, FS)

    assert [q.prospect_id for q in queue.prospects] == expected
    assert queue.prepared_at == NOW
    assert queue.path == f"imports/chrome/prospect_checks/{org.id}/queue.json"
    on_disk = json.loads((checks_dir(org.id) / "queue.json").read_text(encoding="utf-8"))
    assert on_disk["preparedAt"] == NOW.isoformat()
    first = on_disk["prospects"][0]
    assert set(first) == {"prospectId", "platform", "handle", "profileUrl", "followersStored"}
    handle = next(
        p.handles.tiktok_handle for p in list_prospects(conn, org.id) if p.id == expected[0]
    )
    assert handle is not None
    assert first == {
        "prospectId": expected[0],
        "platform": "tiktok",
        "handle": handle.lstrip("@"),
        "profileUrl": f"https://www.tiktok.com/{handle}",
        "followersStored": 42000,
    }


def youtube_prospect(conn: sqlite3.Connection, org: Organization, **handles: Any) -> int:
    record_prospect(
        conn,
        org.id,
        ProspectFound(
            name="Canal",
            platform="youtube",
            source="youtube_search",
            subject="vlog",
            evidence_url="https://www.youtube.com/watch?v=x",
            seen_on=DAY,
            followers=5000,
            country="RO",
            **handles,
        ),
    )
    return int(
        conn.execute(
            "SELECT id FROM star_prospects WHERE org_id = ? AND platform = 'youtube'"
            " ORDER BY id DESC",
            (org.id,),
        ).fetchone()[0]
    )


def test_queue_skips_prospect_without_any_handle_or_id(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add(conn, org, "@ana")
    conn.execute("UPDATE star_prospects SET tiktok_handle = NULL WHERE org_id = ?", (org.id,))
    youtube_prospect(conn, org, youtube_handle=None)
    assert write_queue(conn, org.id, NOW, FS).prospects == []


def test_queue_youtube_channel_id_only(conn: sqlite3.Connection, org: Organization) -> None:
    pid = youtube_prospect(conn, org, youtube_channel_id="UCnohandle")
    [item] = write_queue(conn, org.id, NOW, FS).prospects
    assert (item.prospect_id, item.platform, item.handle) == (pid, "youtube", "UCnohandle")
    assert item.profile_url == "https://www.youtube.com/channel/UCnohandle"
    # a check file for it, named by the channel id, is accepted
    check_file(org, pid, "UCnohandle", platform="youtube")
    assert import_checks(conn, org.id).loaded == 1


def test_import_rejects_wrong_handle_for_prospect(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ana = add(conn, org, "@ana")
    add(conn, org, "@bob")
    check_file(org, ana, "bob")  # bob's file, ana's id

    result = import_checks(conn, org.id)

    assert (result.loaded, result.skipped) == (0, 1)
    assert "handle bob is not the handle of prospect" in result.warnings[0]
    assert prospect(conn, org, ana).check is None
    assert conn.execute("SELECT COUNT(*) FROM star_prospect_checks").fetchone()[0] == 0


def test_import_accepts_handle_in_other_case(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@Ana")
    check_file(org, pid, "ANA")
    assert import_checks(conn, org.id).loaded == 1


def test_skipped_file_moves_aside_and_prospect_is_queued_again(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@ana")
    path = check_file(org, pid, found=None)
    result = import_checks(conn, org.id)
    assert (result.loaded, result.skipped) == (0, 1)
    assert "found" in result.warnings[0] and "rejected/" in result.warnings[0]
    assert not path.exists()  # the session no longer finds it, so it checks ana again
    assert (checks_dir(org.id) / "rejected" / path.name).is_file()
    assert [q.prospect_id for q in write_queue(conn, org.id, NOW, FS).prospects] == [pid]
    assert import_checks(conn, org.id) == CheckImport(loaded=0, skipped=0, warnings=[])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("private", "true"),
        ("followers", "41.2K"),
        ("accountKind", "Brand"),
        ("romanian", "yes"),
        ("found", "true"),
        ("postedBogus", 1),
    ],
)
def test_import_rejects_wrong_types_and_unknown_fields(
    conn: sqlite3.Connection, org: Organization, field: str, value: Any
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, **{field: value})
    result = import_checks(conn, org.id)
    assert (result.loaded, result.skipped) == (0, 1)
    assert field in result.warnings[0]
    assert prospect(conn, org, pid).check is None


def test_import_rejects_unknown_post_field(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, posts=[{"url": "u", "views": "12", "likes": 3}])
    result = import_checks(conn, org.id)
    assert result.skipped == 1 and "posts.0" in result.warnings[0]


def test_posted_ago_to_date() -> None:
    day = date(2026, 12, 13)
    assert posted_ago_to_date("2 weeks ago", day) == date(2026, 11, 29)
    assert posted_ago_to_date("Streamed 3 days ago", day) == date(2026, 12, 10)
    assert posted_ago_to_date("5 hours ago", day) == day
    assert posted_ago_to_date("1 month ago", day) == date(2026, 11, 13)
    assert posted_ago_to_date("2 years ago", day) == date(2024, 12, 13)
    assert posted_ago_to_date("yesterday", day) is None
    assert posted_ago_to_date("Premiered soon", day) is None
    assert posted_ago_to_date(None, day) is None


def test_posted_ago_counts_from_check_day_and_unknown_stays_unknown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = youtube_prospect(conn, org, youtube_handle="@canal")
    texts = ["1 day ago", "2 weeks ago", "3 weeks ago", "2 months ago", "yesterday", None]
    posts = [
        {"url": f"https://www.youtube.com/watch?v={i}", "postedAt": None, "postedAgo": t,
         "views": 4000, "paidLabel": None}
        for i, t in enumerate(texts)
    ]  # fmt: skip
    check_file(org, pid, "canal", platform="youtube", posts=posts)
    assert import_checks(conn, org.id).loaded == 1
    stored = json.loads(conn.execute("SELECT posts_json FROM star_prospect_checks").fetchone()[0])
    assert [p["postedAt"] for p in stored] == [
        "2026-12-12", "2026-11-29", "2026-11-22", "2026-10-14", None, None
    ]  # fmt: skip
    check = prospect(conn, org, pid).check
    assert check is not None and check.posts_30d == 3


def test_queue_and_import_are_per_org(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    mine = add(conn, org, "@ana")
    record_prospect(conn, other.id, found("@bob", url="https://www.tiktok.com/@bob/video/1"))
    theirs = int(
        conn.execute("SELECT id FROM star_prospects WHERE org_id = ?", (other.id,)).fetchone()[0]
    )
    write_queue(conn, org.id, NOW, FS)
    write_queue(conn, other.id, NOW, FS)
    first = json.loads((checks_dir(org.id) / "queue.json").read_text(encoding="utf-8"))
    second = json.loads((checks_dir(other.id) / "queue.json").read_text(encoding="utf-8"))
    assert [p["prospectId"] for p in first["prospects"]] == [mine]
    assert [p["prospectId"] for p in second["prospects"]] == [theirs]

    check_file(org, mine, "ana")
    bad = check_file(other, theirs, "bob", found=None)
    result = import_checks(conn, org.id)
    assert (result.loaded, result.skipped, result.warnings) == (1, 0, [])
    assert bad.is_file()  # org 1's import neither read nor moved org 2's file
    other_result = import_checks(conn, other.id)
    assert other_result.skipped == 1 and "tiktok-bob.json" in other_result.warnings[0]
    assert import_checks(conn, org.id).warnings == []


def test_queue_overwrites_file(conn: sqlite3.Connection, org: Organization) -> None:
    first = add(conn, org, "@ana")
    write_queue(conn, org.id, NOW, FS)
    set_status(conn, org.id, first, "dismissed")
    second = add(conn, org, "@bob")
    write_queue(conn, org.id, NOW + timedelta(hours=1), FS)
    on_disk = json.loads((checks_dir(org.id) / "queue.json").read_text(encoding="utf-8"))
    assert [p["prospectId"] for p in on_disk["prospects"]] == [second]
    assert on_disk["preparedAt"] == (NOW + timedelta(hours=1)).isoformat()


def test_import_stores_check_and_prospect_shows_verdict(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@ana")
    assert prospect(conn, org, pid).check is None
    (screens(org) / "tiktok-ana.png").write_bytes(b"png")
    check_file(org, pid)

    result = import_checks(conn, org.id)

    assert (result.loaded, result.skipped, result.warnings) == (1, 0, [])
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.verdict == "confirmed"
    assert check.followers_seen == 42000 and check.posts_30d == 12
    assert check.screenshot_url == "/media/prospect_checks/tiktok-ana.png"
    assert (data_dir() / "media" / "prospect_checks" / "tiktok-ana.png").read_bytes() == b"png"


def test_import_stores_content_style(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, contentStyle="edits", contentStyleReason="Slideshows set to songs.")
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.content_style == "edits"
    assert check.content_style_reason == "Slideshows set to songs."
    assert check.verdict == "rejected"


def test_import_null_content_style_is_not_checked(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, contentStyle=None, contentStyleReason=None)
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.content_style is None
    assert "Content style not checked yet" in check.reasons


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("contentStyle", "dances"),
        ("adRisks", "profanity"),
        ("adRisks", {"a": 1}),
        ("adRisks", ["profanity", 3]),
        ("adRisksReason", 7),
        ("adRiskz", []),
    ],
)
def test_import_rejects_bad_content_and_ad_keys(
    conn: sqlite3.Connection, org: Organization, field: str, value: Any
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, **{field: value})
    result = import_checks(conn, org.id)
    assert (result.loaded, result.skipped) == (0, 1)
    assert prospect(conn, org, pid).check is None


def test_import_stores_ad_risks(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, adRisks=["profanity", "gambling", "profanity"], adRisksReason="Captions.")
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.ad_risks == ["profanity", "gambling"]
    assert check.ad_risks_reason == "Captions."
    assert check.verdict == "rejected"
    assert "Not ad-friendly: profanity, gambling" in check.reasons


def test_import_null_ad_risks_is_not_checked(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, adRisks=None, adRisksReason=None)
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.ad_risks is None
    assert check.verdict == "doubtful"
    assert "Ad-friendliness not checked yet" in check.reasons


@pytest.mark.parametrize("risks", [["swearing"], ["nudity"], ["profanity", "swearing"]])
def test_import_unknown_ad_risk_is_never_ad_friendly(
    conn: sqlite3.Connection, org: Organization, risks: list[str]
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, adRisks=risks, adRisksReason="Saw it in the captions.")
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.ad_risks is None
    assert check.verdict == "doubtful"
    assert "Ad-friendliness not checked yet" in check.reasons
    assert check.ad_risks_reason is not None
    assert "Saw it in the captions." in check.ad_risks_reason
    assert ", ".join(risks) in check.ad_risks_reason


def test_import_empty_ad_risks_kept(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid)
    import_checks(conn, org.id)
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.ad_risks == [] and check.verdict == "confirmed"


def test_import_keeps_double_dot_handle_and_its_screenshot(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@luca..777")
    (screens(org) / "tiktok-luca..777.png").write_bytes(b"png")
    check_file(org, pid, "luca..777", screenshot="screens/tiktok-luca..777.png")

    result = import_checks(conn, org.id)

    assert (result.loaded, result.skipped) == (1, 0)
    check = prospect(conn, org, pid).check
    assert check is not None
    assert check.screenshot_url == "/media/prospect_checks/tiktok-luca..777.png"
    assert (data_dir() / "media" / "prospect_checks" / "tiktok-luca..777.png").is_file()


def test_import_skips_unknown_and_other_org(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    mine = add(conn, org, "@ana")
    record_prospect(conn, other.id, found("@bob", url="https://www.tiktok.com/@bob/video/1"))
    theirs = int(
        conn.execute("SELECT id FROM star_prospects WHERE org_id = ?", (other.id,)).fetchone()[0]
    )
    check_file(org, 999, "ghost")
    check_file(org, theirs, "bob")
    check_file(org, mine, "ana", platform="youtube")

    result = import_checks(conn, org.id)

    assert (result.loaded, result.skipped) == (0, 3)
    assert len(result.warnings) == 3
    assert conn.execute("SELECT COUNT(*) FROM star_prospect_checks").fetchone()[0] == 0


def test_import_skips_dismissed(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    set_status(conn, org.id, pid, "dismissed")
    check_file(org, pid)
    result = import_checks(conn, org.id)
    assert (result.loaded, result.skipped, len(result.warnings)) == (0, 1, 1)


def test_import_skips_bad_json(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid)
    (results_dir(org.id) / "tiktok-broken.json").write_text("{not json", encoding="utf-8")
    check_file(org, pid, "late", checkedAt="yesterday")

    result = import_checks(conn, org.id)

    assert (result.loaded, result.skipped) == (1, 2)
    assert any("tiktok-broken.json" in w for w in result.warnings)
    assert any("checkedAt" in w for w in result.warnings)


def test_import_keeps_newer_check(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, followers=41000)
    import_checks(conn, org.id)
    older = (CHECKED_AT - timedelta(days=2)).isoformat()
    check_file(org, pid, followers=10, checkedAt=older)

    result = import_checks(conn, org.id)

    assert result.loaded == 0 and result.skipped == 1
    check = prospect(conn, org, pid).check
    assert check is not None
    assert (check.followers_seen, check.checked_at) == (41000, CHECKED_AT)


def test_import_replaces_with_newer_check(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid, followers=41000)
    import_checks(conn, org.id)
    check_file(org, pid, followers=43000, checkedAt=(CHECKED_AT + timedelta(days=1)).isoformat())
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None and check.followers_seen == 43000


def test_import_rejects_unsafe_screenshot(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    outside = checks_dir(org.id).parent / "etc"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "x.png").write_bytes(b"secret")
    (screens(org) / "x.png").write_bytes(b"inside")
    check_file(org, pid, screenshot="../../etc/x.png")

    result = import_checks(conn, org.id)

    assert result.loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None and check.screenshot_url is None
    media = data_dir() / "media"
    assert not media.exists() or not any(media.rglob("*.png"))


def test_import_missing_screenshot_still_stores(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid)  # no file in screens/
    assert import_checks(conn, org.id).loaded == 1
    check = prospect(conn, org, pid).check
    assert check is not None and check.screenshot_url is None


def test_import_ignores_queue_file(conn: sqlite3.Connection, org: Organization) -> None:
    add(conn, org, "@ana")
    write_queue(conn, org.id, NOW, FS)
    assert import_checks(conn, org.id) == CheckImport(loaded=0, skipped=0, warnings=[])


def test_import_without_folder(conn: sqlite3.Connection, org: Organization) -> None:
    assert import_checks(conn, org.id) == CheckImport(loaded=0, skipped=0, warnings=[])


def test_tiktok_date_from_video_id(conn: sqlite3.Connection, org: Organization) -> None:
    ts = int(datetime(2026, 12, 1, 15, 0, tzinfo=UTC).timestamp())
    video = (ts << 32) | 12345
    url = f"https://www.tiktok.com/@x/video/{video}"
    assert tiktok_posted_on(url) == date(2026, 12, 1)
    assert tiktok_posted_on("https://www.youtube.com/watch?v=123") is None
    assert tiktok_posted_on("https://www.tiktok.com/@x/video/abc") is None
    assert tiktok_posted_on("https://www.tiktok.com/@x") is None

    pid = add(conn, org, "@ana")
    posts = [{"url": url, "postedAt": None, "views": 4000, "paidLabel": None}]
    check_file(org, pid, posts=posts)
    import_checks(conn, org.id)
    check = prospect(conn, org, pid).check
    assert check is not None and check.posts_30d == 1


def test_paid_label_null_kept(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, "@ana")
    posts = [
        {"url": f"https://www.instagram.com/p/{i}/", "postedAt": None, "views": 4000,
         "paidLabel": None}
        for i in range(3)
    ]  # fmt: skip
    check_file(org, pid, posts=posts)
    assert import_checks(conn, org.id).loaded == 1
    stored = json.loads(conn.execute("SELECT posts_json FROM star_prospect_checks").fetchone()[0])
    assert [p["paidLabel"] for p in stored] == [None, None, None]
    assert [p["postedAt"] for p in stored] == [None, None, None]


def test_threshold_change_applies_without_reimport(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, "@ana")
    check_file(org, pid)
    import_checks(conn, org.id)
    strict = FS.model_copy(
        update={"profile_check": FS.profile_check.model_copy(update={"min_posts_30d": 20})}
    )
    loose = load_check(conn, pid, 42000, FS.profile_check)
    hard = load_check(conn, pid, 42000, strict.profile_check)
    assert loose is not None and loose.verdict == "confirmed"
    assert hard is not None and hard.verdict == "doubtful"
    listed = [prospect(conn, org, pid, cfg=c).check for c in (FS, strict)]
    assert [c.verdict if c else None for c in listed] == ["confirmed", "doubtful"]
