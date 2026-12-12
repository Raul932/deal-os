import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services import cache, ingest, ledger, llm
from app.services.cache import JsonValue
from app.services.content import IngestedPost
from app.services.content_profile import FitInput, build_content_profile, profile_inputs
from app.services.creators import creator_summary
from app.services.indexing import IndexDeps, index_creators
from app.services.llm import LlmError
from app.services.orgs import add_creator, create_org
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
