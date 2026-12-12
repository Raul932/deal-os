import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import cache, indexing, ingest, ledger, llm
from app.services.cache import JsonValue
from app.services.content import IngestedPost
from app.services.content_profile import (
    FitInput,
    ProfileBudget,
    build_content_profile,
    profile_inputs,
)
from app.services.creators import creator_summary
from app.services.indexing import IndexDeps, index_creators
from app.services.llm import LlmError, LlmQuotaError
from app.services.orgs import add_creator, create_org
from scripts import content_profiles
from tests.test_indexing import no_cover
from tests.test_ledger import tiktok_post

PROFILE = (
    "She films short comedy sketches about student life in Bucharest for teenagers and young"
    " adults, in a fast, ironic tone."
)


@pytest.fixture(autouse=True)
def private_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The LLM cache goes to a temp directory, never to the shared data/."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


class FakeClient:
    """Answers with `answer`, or raises `LlmError` when it is None; records every user text."""

    def __init__(self, answer: dict[str, object] | None = None) -> None:
        self.answer = answer
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake-profile"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        if self.answer is None:
            raise LlmError("Gemini returned 500")
        return json.dumps(self.answer)


def creator(conn: sqlite3.Connection, org_id: int, name: str = "Selly", **handles: str) -> int:
    return add_creator(conn, org_id, CreatorCreate.model_validate({"name": name, **handles}))[0].id


def post(conn: sqlite3.Connection, creator_id: int, external_id: str, title: str) -> int:
    cur = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, title, caption,"
        " posted_at, hashtags_json) VALUES (?, 'tiktok', ?, ?, ?, ?, ?, ?)",
        (
            creator_id,
            external_id,
            f"https://www.tiktok.com/@selly/video/{external_id}",
            title,
            "x" * 300,
            "2026-12-01T10:00:00+00:00",
            json.dumps(["comedy"]),
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def paid_ad(conn: sqlite3.Connection, creator_id: int, item_id: int, category: str) -> None:
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, posted_at) VALUES (?, ?, 'Pepsi', ?, 'paid_ad', '2026-12-01')",
        (creator_id, item_id, category),
    )
    conn.commit()


def stored(conn: sqlite3.Connection, creator_id: int) -> str | None:
    return conn.execute(
        "SELECT content_profile FROM creators WHERE id = ?", (creator_id,)
    ).fetchone()[0]


def test_profile_is_stored_and_returned(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org.id)
    post(conn, cid, "p1", "Prima zi la facultate")
    post(conn, cid, "p2", "Colegul de cameră")
    fake = FakeClient({"summary": PROFILE})

    summary = build_content_profile(conn, cid, client=fake)

    assert summary == PROFILE
    assert stored(conn, cid) == PROFILE
    assert len(fake.users) == 1
    sent = json.loads(fake.users[0])
    assert sent["creator"] == "Selly"
    assert {p["title"] for p in sent["posts"]} == {"Prima zi la facultate", "Colegul de cameră"}
    assert all(len(p["caption"]) == 200 for p in sent["posts"])
    assert creator_summary(conn, cid, date(2026, 12, 13)).content_profile == PROFILE


def test_no_posts_makes_no_call(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org.id)
    fake = FakeClient({"summary": PROFILE})

    assert build_content_profile(conn, cid, client=fake) is None
    assert fake.users == []
    assert stored(conn, cid) is None


def test_model_failure_leaves_the_index_ready(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def posts(*args: object, **kwargs: object) -> list[IngestedPost]:
        return [
            tiktok_post("t1", "Clip nou", cover=None),
            tiktok_post("t2", "Alt clip", cover=None),
        ]

    failing = FakeClient(None)

    def client_for(tier: llm.Tier) -> FakeClient:
        return failing

    monkeypatch.setattr(ingest, "latest_posts", posts)
    monkeypatch.setattr(ledger, "evidence_image", no_cover)
    monkeypatch.setattr(llm, "client_for", client_for)
    cid = creator(conn, org.id, tiktok_handle="@selly")

    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))

    row = conn.execute(
        "SELECT index_status, index_error, content_profile FROM creators WHERE id = ?", (cid,)
    ).fetchone()
    assert (row["index_status"], row["index_error"], row["content_profile"]) == (
        "ready",
        None,
        None,
    )
    assert failing.users  # the step ran and its failure was swallowed


def test_profile_inputs_count_paid_posts_by_category(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = creator(conn, org.id)
    first = post(conn, cid, "p1", "Reclamă 1")
    second = post(conn, cid, "p2", "Reclamă 2")
    paid_ad(conn, cid, first, "soft_drinks")
    paid_ad(conn, cid, second, "soft_drinks")
    conn.execute(
        "UPDATE creators SET content_profile = ?, tone_summary = 'Calm.' WHERE id = ?",
        (PROFILE, cid),
    )
    conn.commit()
    stranger = creator(conn, create_org(conn, "Other Org").id, "Stranger")

    inputs = profile_inputs(conn, org.id, [cid, stranger])

    assert inputs == {
        cid: FitInput(
            name="Selly",
            content_profile=PROFILE,
            tone_summary="Calm.",
            paid_categories={"soft_drinks": 2},
            top_age_band=None,
        )
    }


class QuotaClient:
    """Answers the profile prompt, or raises a 429 after `ok` answers; records every call."""

    def __init__(self, ok: int = 0) -> None:
        self.ok = ok
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "quota-fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        if len(self.users) > self.ok:
            raise LlmQuotaError("Gemini rate limit: try again in a minute")
        return json.dumps({"summary": PROFILE})


def nothing(*args: object, **kwargs: object) -> None:
    """Stands in for an indexing step: the creators are already ready."""


def three_ready_creators(conn: sqlite3.Connection, org_id: int) -> list[int]:
    ids = [creator(conn, org_id, name, tiktok_handle=f"@{name}") for name in ("A", "B", "C")]
    for cid in ids:
        post(conn, cid, f"p{cid}", f"Clip {cid}")
    return ids


def ready(conn: sqlite3.Connection, ids: list[int]) -> None:
    for cid in ids:
        conn.execute("UPDATE creators SET index_status = 'ready' WHERE id = ?", (cid,))
    conn.commit()


def test_indexing_stops_profile_calls_at_the_first_429(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def build(conn: sqlite3.Connection, creator_id: int, **kwargs: object) -> None:
        calls.append(creator_id)
        raise LlmQuotaError("Gemini rate limit: try again in a minute")

    ids = three_ready_creators(conn, org.id)
    ready(conn, ids)
    monkeypatch.setattr(indexing, "build_content_profile", build)
    monkeypatch.setattr(indexing, "_run", nothing)
    monkeypatch.setattr(indexing, "_estimate_audience", nothing)

    index_creators(org.id, ids, IndexDeps(None, "TOKEN"))

    assert calls == [ids[0]]  # the second and third creator made no call
    states = [
        conn.execute("SELECT index_status FROM creators WHERE id = ?", (cid,)).fetchone()[0]
        for cid in ids
    ]
    assert states == ["ready", "ready", "ready"]


def test_indexing_caps_profile_calls_per_run(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def build(conn: sqlite3.Connection, creator_id: int, **kwargs: object) -> str:
        calls.append(creator_id)
        return PROFILE

    ids = three_ready_creators(conn, org.id)
    ready(conn, ids)
    monkeypatch.setattr(indexing, "build_content_profile", build)
    monkeypatch.setattr(indexing, "ProfileBudget", lambda: ProfileBudget(cap=2))
    monkeypatch.setattr(indexing, "_run", nothing)
    monkeypatch.setattr(indexing, "_estimate_audience", nothing)

    index_creators(org.id, ids, IndexDeps(None, "TOKEN"))

    assert calls == ids[:2]


def test_script_stops_at_the_first_429_and_lists_what_is_left(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    three_ready_creators(conn, org.id)
    fake = QuotaClient(ok=1)

    code = content_profiles.main(["--org", org.slug], client=fake)

    out = capsys.readouterr().out
    assert code == 1
    assert len(fake.users) == 2  # one answer, then the 429: the third creator was never asked
    assert "2 creators left: B, C" in out
    assert "quota is used up" in out
    assert stored(conn, 1) == PROFILE  # what was done is saved


def test_script_resumes_with_the_creators_still_without_a_profile(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = three_ready_creators(conn, org.id)
    conn.execute("UPDATE creators SET content_profile = ? WHERE id = ?", (PROFILE, ids[0]))
    conn.commit()
    fake = QuotaClient(ok=5)

    code = content_profiles.main(["--org", org.slug], client=fake)

    assert code == 0
    assert len(fake.users) == 2  # A has one already
    assert "A: has a profile already" in capsys.readouterr().out


def test_script_stops_at_its_call_cap(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    three_ready_creators(conn, org.id)
    fake = QuotaClient(ok=5)

    code = content_profiles.main(["--org", org.slug, "--max-calls", "2"], client=fake)

    assert code == 1
    assert len(fake.users) == 2
    out = capsys.readouterr().out
    assert "call cap reached" in out
    assert "1 creators left: C" in out


def test_unchanged_posts_are_not_sent_to_the_model_again(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = creator(conn, org.id)
    post(conn, cid, "p1", "Prima zi la facultate")
    fake = FakeClient({"summary": PROFILE})

    build_content_profile(conn, cid, client=fake)
    build_content_profile(conn, cid, client=fake)  # a reindex with the same posts: cache hit
    assert len(fake.users) == 1

    post(conn, cid, "p2", "Un clip nou")
    build_content_profile(conn, cid, client=fake)  # new content: asked again
    assert len(fake.users) == 2
