import json
import sqlite3
from pathlib import Path

import httpx2
import pytest
from chromadb import Collection

from app.models.schemas import Audience, CreatorCreate, Organization, ParsedBrief, SponsorCreate
from app.services import cache
from app.services.audience import (
    COMMENT_CHARS,
    DEFAULT_UNDER18_MAX_SHARE,
    SAMPLE_SIZE,
    audience_fit,
    brief_under18_limit,
    combined_target,
    creator_audience,
    estimate_audience,
    index_audience,
    sample_comments,
    store_estimate,
    under18_share,
)
from app.services.cache import JsonValue
from app.services.content import IngestedPost, upsert_content_items
from app.services.llm import LlmValidationError
from app.services.orgs import add_creator, add_sponsor
from app.services.vectors import comments_collection
from app.services.youtube import Comment, YouTubeClient, YouTubeError
from tests.chroma_fakes import FakeEmbedding

ESTIMATE: dict[str, JsonValue] = {
    "age_band_shares": {"13-17": 0.2, "18-24": 0.48, "25-34": 0.2, "35+": 0.1},  # sums to 0.98
    "confidence": 0.7,
    "country_shares": {"ro": 0.8, "IT": 0.1, "OTHER": 0.1},
    "language_mix": {"ro": 0.9, "en": 0.1},
    "sentiment": 0.4,
}


class FakeClient:
    def __init__(self, *answers: dict[str, JsonValue]) -> None:
        self.answers = [json.dumps(a) for a in answers] or [json.dumps(ESTIMATE)]
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        return self.answers[min(len(self.users), len(self.answers)) - 1]


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


def _video(v: int, n: int = 100) -> list[Comment]:
    return [
        Comment(
            id=f"c{v}-{r}", video_id=f"v{v}", text=f"v{v} r{r} " + "x" * 400, like_count=r, rank=r
        )
        for r in range(n)
    ]


def test_sample_round_robin_and_cap() -> None:
    videos = [_video(v) for v in range(4)]
    sample = sample_comments(videos)
    assert len(sample) == SAMPLE_SIZE == 300
    assert [s.split()[:2] for s in sample[:4]] == [[f"v{v}", "r0"] for v in range(4)]
    assert sample[4].startswith("v0 r1 ")
    assert all(len(s) <= COMMENT_CHARS for s in sample)
    assert len(sample[0]) == COMMENT_CHARS
    assert sample_comments(videos) == sample


def test_estimate_normalises_age_shares() -> None:
    audience = estimate_audience(["salut", "super"], client=FakeClient())
    assert audience.source == "estimated"
    assert sum(audience.age_band_shares.values()) == pytest.approx(1.0, abs=1e-12)
    # The remainder goes to the largest band: 0.48 + 0.02.
    assert audience.age_band_shares["18-24"] == 0.5
    assert audience.country_shares == {"RO": 0.8, "IT": 0.1, "OTHER": 0.1}
    assert audience.confidence == 0.7
    assert audience.sentiment == 0.4


def test_estimate_user_text_lists_comments() -> None:
    fake = FakeClient()
    estimate_audience(["salut", "super"], client=fake)
    assert fake.users == ["Comments:\n- salut\n- super"]


def test_estimate_bad_band_retries_then_fails() -> None:
    bad = dict(ESTIMATE, age_band_shares={"12-15": 1.0})
    fake = FakeClient(bad, bad)
    with pytest.raises(LlmValidationError):
        estimate_audience(["salut"], client=fake)
    assert len(fake.users) == 2


def test_estimate_shares_not_summing_to_one_retry() -> None:
    low = dict(ESTIMATE, age_band_shares={"18-24": 0.5, "25-34": 0.2})
    fake = FakeClient(low, ESTIMATE)
    audience = estimate_audience(["salut"], client=fake)
    assert len(fake.users) == 2
    assert audience.age_band_shares["18-24"] == 0.5


def test_estimate_cached_second_call_no_model_call() -> None:
    fake = FakeClient()
    first = estimate_audience(["salut"], client=fake)
    assert estimate_audience(["salut"], client=fake) == first
    assert len(fake.users) == 1


def _creator(conn: sqlite3.Connection, org: Organization) -> int:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Selly"))
    return creator.id


def _row(conn: sqlite3.Connection, creator_id: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()


VERIFIED = Audience(
    source="verified",
    age_band_shares={"18-24": 0.9, "25-34": 0.1},
    country_shares={"RO": 1.0},
    language_mix={"ro": 1.0},
)


def test_store_estimate_writes_aggregates(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    audience = estimate_audience(["salut"], client=FakeClient())
    store_estimate(conn, cid, audience)
    row = _row(conn, cid)
    assert row["audience_source"] == "estimated"
    assert Audience.model_validate_json(row["estimated_audience_json"]) == audience
    assert json.loads(row["audience_age_json"]) == audience.age_band_shares
    assert json.loads(row["diaspora_json"]) == audience.country_shares


def test_store_estimate_keeps_verified_source(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified' WHERE id = ?",
        (VERIFIED.model_dump_json(), cid),
    )
    store_estimate(conn, cid, estimate_audience(["salut"], client=FakeClient()))
    assert _row(conn, cid)["audience_source"] == "verified"


def test_creator_audience_prefers_verified(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    assert creator_audience(_row(conn, cid)) is None
    estimate = estimate_audience(["salut"], client=FakeClient())
    store_estimate(conn, cid, estimate)
    assert creator_audience(_row(conn, cid)) == estimate
    conn.execute(
        "UPDATE creators SET verified_audience_json = ? WHERE id = ?",
        (VERIFIED.model_dump_json(), cid),
    )
    assert creator_audience(_row(conn, cid)) == VERIFIED


def test_creator_audience_bad_json_is_none(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _creator(conn, org)
    conn.execute("UPDATE creators SET estimated_audience_json = '{nope' WHERE id = ?", (cid,))
    assert creator_audience(_row(conn, cid)) is None


# --- index_audience ----------------------------------------------------------------------


def with_videos(conn: sqlite3.Connection, org: Organization, name: str, n: int) -> sqlite3.Row:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name=name))
    posts = [
        IngestedPost(
            platform="youtube",
            external_id=f"{name}-v{i}",
            url=f"https://www.youtube.com/watch?v={name}-v{i}",
            posted_at=f"2026-12-{i + 1:02d}T00:00:00Z",
            views=None,
            comments_count=None,
        )
        for i in range(n)
    ]
    upsert_content_items(conn, creator.id, posts)
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator.id,)).fetchone()


class FakeYouTube(YouTubeClient):
    def __init__(self, fail_for: str = "", empty: bool = False) -> None:
        super().__init__("KEY")
        self.fail_for = fail_for
        self.empty = empty
        self.commented: list[str] = []

    def top_comments(self, video_id: str, limit: int = 100) -> list[Comment]:
        self.commented.append(video_id)
        if self.fail_for and video_id.startswith(self.fail_for):
            raise YouTubeError("commentThreads returned 500")
        if self.empty:
            return []
        return [
            Comment(f"{video_id}-c{r}", video_id, f"{video_id} text {r}", 1, r) for r in range(3)
        ]


def _collection(tmp_path: Path) -> Collection:
    return comments_collection(tmp_path / "chroma", FakeEmbedding())


def test_index_audience_stores_estimate_and_comments(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    rows = [with_videos(conn, org, "Ana", 2), with_videos(conn, org, "Bogdan", 2)]
    collection = _collection(tmp_path)
    reports = index_audience(conn, rows, FakeYouTube(), collection=collection, client=FakeClient())
    assert [(r.creator, r.videos, r.comments, r.estimated, r.error) for r in reports] == [
        ("Ana", 2, 6, True, None),
        ("Bogdan", 2, 6, True, None),
    ]
    assert collection.count() == 12
    for row in rows:
        stored = conn.execute("SELECT * FROM creators WHERE id = ?", (row["id"],)).fetchone()
        assert stored["audience_source"] == "estimated"
        assert creator_audience(stored) is not None


def test_index_audience_reads_newest_ten_videos(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    row = with_videos(conn, org, "Ana", 12)
    youtube = FakeYouTube()
    index_audience(conn, [row], youtube, collection=_collection(tmp_path), client=FakeClient())
    assert youtube.commented == [f"Ana-v{i}" for i in range(11, 1, -1)]


def test_index_audience_one_failure_does_not_stop_others(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    rows = [with_videos(conn, org, "Ana", 2), with_videos(conn, org, "Bogdan", 2)]
    conn.execute("UPDATE creators SET index_status = 'ready' WHERE id = ?", (rows[0]["id"],))
    reports = index_audience(
        conn,
        rows,
        FakeYouTube(fail_for="Ana"),
        collection=_collection(tmp_path),
        client=FakeClient(),
    )
    assert reports[0].estimated is False
    assert reports[0].error == (
        "Ana-v1: commentThreads returned 500; Ana-v0: commentThreads returned 500"
    )
    assert (reports[1].estimated, reports[1].error) == (True, None)
    ana = conn.execute("SELECT * FROM creators WHERE id = ?", (rows[0]["id"],)).fetchone()
    assert ana["index_status"] == "ready"
    assert ana["estimated_audience_json"] is None


def test_index_audience_llm_failure_is_that_creators_error(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    row = with_videos(conn, org, "Ana", 1)
    bad = dict(ESTIMATE, age_band_shares={"12-15": 1.0})
    [report] = index_audience(
        conn, [row], FakeYouTube(), collection=_collection(tmp_path), client=FakeClient(bad, bad)
    )
    assert report.estimated is False
    assert report.error is not None and "failed validation" in report.error


def test_index_audience_no_comments_no_estimate(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    row = with_videos(conn, org, "Ana", 2)
    fake = FakeClient()
    [report] = index_audience(
        conn, [row], FakeYouTube(empty=True), collection=_collection(tmp_path), client=fake
    )
    assert (report.videos, report.comments, report.estimated, report.error) == (2, 0, False, None)
    assert fake.users == []


def test_index_audience_second_run_no_external_calls(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    rows = [with_videos(conn, org, "Ana", 2)]
    threads = (Path(__file__).parent / "fixtures" / "youtube" / "comment_threads.json").read_text(
        encoding="utf-8"
    )

    def serve(request: httpx2.Request) -> httpx2.Response:
        video = request.url.params["videoId"]
        return httpx2.Response(200, text=threads.replace("Ugthread", f"{video}-"))

    http = httpx2.Client(transport=httpx2.MockTransport(serve))
    youtube = YouTubeClient("KEY", http)
    collection = _collection(tmp_path)
    index_audience(conn, rows, youtube, collection=collection, client=FakeClient())
    assert cache.stats.misses == 3  # two videos, one estimate
    cache.reset_stats()
    fake = FakeClient()
    [report] = index_audience(conn, rows, youtube, collection=collection, client=fake)
    assert report.estimated is True
    assert cache.stats.misses == 0
    assert fake.users == []


# --- audience fit and the under-18 limit -------------------------------------------------

HAND = Audience(
    source="estimated",
    age_band_shares={"13-17": 0.2, "18-24": 0.5, "25-34": 0.2, "35+": 0.1},
    country_shares={"RO": 0.8, "IT": 0.1, "OTHER": 0.1},
    language_mix={"ro": 1.0},
)


def test_audience_fit_hand_cases() -> None:
    # (0.5 + 0.2) × 0.8 = 0.56; with IT: 0.7 × (0.8 + 0.1) = 0.63
    assert audience_fit(HAND, ["18-24", "25-34"], ["RO"]) == pytest.approx(0.56)
    assert audience_fit(HAND, ["18-24", "25-34"], ["RO", "IT"]) == pytest.approx(0.63)
    assert audience_fit(None, ["18-24"], ["RO"]) is None


def test_audience_fit_no_targets_is_one() -> None:
    assert audience_fit(HAND, [], []) == 1.0


def test_audience_fit_empty_country_shares_ignores_countries() -> None:
    no_countries = HAND.model_copy(update={"country_shares": {}})
    assert audience_fit(no_countries, ["18-24"], ["RO"]) == pytest.approx(0.5)


def test_under18_share() -> None:
    assert under18_share(HAND) == 0.2
    # no "13-17" band: unknown, never 0%
    assert under18_share(HAND.model_copy(update={"age_band_shares": {"18-24": 1.0}})) is None


def _brief(brand: str | None, limit: float | None = None) -> ParsedBrief:
    return ParsedBrief(
        brand=brand,
        category=None,
        budget_eur=1000,
        target_age_bands=[],
        target_countries=[],
        objectives=[],
        mandatory_messages=[],
        exclusions=[],
        max_under18_share=limit,
    )


def test_brief_under18_limit(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Ursus", category="beer", age_restriction="18+ only; never in unsafe scenes"
        ),
    )
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Revolut", category="banking", age_restriction="18+ for credit products"
        ),
    )
    assert brief_under18_limit(conn, org.id, _brief("Ursus", 0.05)) == 0.05
    assert brief_under18_limit(conn, org.id, _brief("Ursus")) == DEFAULT_UNDER18_MAX_SHARE == 0.10
    assert brief_under18_limit(conn, org.id, _brief("Revolut")) is None
    assert brief_under18_limit(conn, org.id, _brief("Nobody Knows")) is None
    assert brief_under18_limit(conn, org.id, _brief(None)) is None


def test_estimate_missing_age_band_retries() -> None:
    missing = dict(ESTIMATE, age_band_shares={"18-24": 0.6, "25-34": 0.4})
    fake = FakeClient(missing, ESTIMATE)
    audience = estimate_audience(["salut"], client=fake)
    assert len(fake.users) == 2
    assert "13-17" in audience.age_band_shares


def test_estimate_country_or_language_sum_off_retries() -> None:
    for field in ("country_shares", "language_mix"):
        bad: dict[str, JsonValue] = {**ESTIMATE, field: {"RO": 0.9, "IT": 0.4, "OTHER": 0.2}}
        fake = FakeClient(bad, ESTIMATE)
        estimate_audience([f"salut {field}"], client=fake)  # own text: own cache key
        assert len(fake.users) == 2, field


def test_audience_fit_is_clamped_to_one() -> None:
    over = HAND.model_copy(update={"country_shares": {"RO": 0.9, "IT": 0.4, "OTHER": 0.2}})
    assert audience_fit(over, [], ["RO", "IT"]) == 1.0


def test_store_estimate_never_overwrites_verified_columns(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _creator(conn, org)
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified',"
        " audience_age_json = ?, diaspora_json = ? WHERE id = ?",
        (VERIFIED.model_dump_json(), '{"18-24": 1.0}', '{"RO": 1.0}', cid),
    )
    store_estimate(conn, cid, estimate_audience(["salut"], client=FakeClient()))
    row = _row(conn, cid)
    assert json.loads(row["audience_age_json"]) == {"18-24": 1.0}
    assert json.loads(row["diaspora_json"]) == {"RO": 1.0}
    assert Audience.model_validate_json(row["estimated_audience_json"]).source == "estimated"


def test_index_audience_chroma_failure_keeps_the_estimate(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> int:
        raise RuntimeError("no embedding model")

    monkeypatch.setattr("app.services.audience.upsert_comments", boom)
    row = with_videos(conn, org, "Ana", 1)
    [report] = index_audience(
        conn, [row], FakeYouTube(), collection=_collection(tmp_path), client=FakeClient()
    )
    assert report.estimated is True
    assert report.error is not None and "no embedding model" in report.error
    assert creator_audience(_row(conn, row["id"])) is not None


def test_index_audience_one_failing_video_keeps_the_rest(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    row = with_videos(conn, org, "Ana", 2)
    youtube = FakeYouTube()
    original = youtube.top_comments

    def flaky(video_id: str, limit: int = 100) -> list[Comment]:
        if video_id == "Ana-v0":
            raise YouTubeError("commentThreads returned 500")
        return original(video_id, limit)

    youtube.top_comments = flaky  # type: ignore[method-assign]
    [report] = index_audience(
        conn, [row], youtube, collection=_collection(tmp_path), client=FakeClient()
    )
    assert (report.estimated, report.comments) == (True, 3)
    assert report.error == "Ana-v0: commentThreads returned 500"


def _aud(ages: dict[str, float], countries: dict[str, float]) -> Audience:
    return Audience(
        source="estimated", age_band_shares=ages, country_shares=countries, language_mix={}
    )


def test_combined_target_weights_by_views() -> None:
    a = _aud({"18-24": 0.6, "25-34": 0.4}, {"RO": 0.9, "OTHER": 0.1})
    b = _aud({"13-17": 0.5, "35+": 0.5}, {"MD": 1.0})
    # 13-17 and 35+ are 0.125 each, below 0.20; MD is 0.25; OTHER is dropped
    assert combined_target([(a, 300_000), (b, 100_000)]) == (["18-24", "25-34"], ["RO", "MD"])


def test_combined_target_empty() -> None:
    assert combined_target([]) == ([], [])


def test_combined_target_band_order_is_age_order() -> None:
    a = _aud({"18-24": 0.3, "35+": 0.7}, {})
    assert combined_target([(a, 1000)]) == (["18-24", "35+"], [])


def test_combined_target_zero_views_still_counts() -> None:
    a = _aud({"18-24": 1.0}, {"RO": 1.0})
    b = _aud({"35+": 1.0}, {"MD": 1.0})
    assert combined_target([(a, 0), (b, 0)]) == (["18-24", "35+"], ["MD", "RO"])
