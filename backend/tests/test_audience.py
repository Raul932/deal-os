import json
import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import Audience, CreatorCreate, Organization
from app.services import cache
from app.services.audience import (
    COMMENT_CHARS,
    SAMPLE_SIZE,
    creator_audience,
    estimate_audience,
    sample_comments,
    store_estimate,
)
from app.services.cache import JsonValue
from app.services.llm import LlmValidationError
from app.services.orgs import add_creator
from app.services.youtube import Comment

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
