import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.db import connect
from app.models.schemas import CreatorCreate, Organization
from app.services import cache, content, indexing, ingest, ledger, llm
from app.services.content import IngestedPost
from app.services.indexing import (
    RESTARTED,
    IndexDeps,
    claim,
    index_creator,
    index_creators,
    needs_index,
    release,
    sweep_interrupted,
)
from app.services.instagram_import import import_path as instagram_import_path
from app.services.orgs import add_creator
from app.services.tiktok_apify import ApifyError
from app.services.vectors import comments_collection
from app.services.youtube import YouTubeClient
from tests.chroma_fakes import FakeEmbedding
from tests.test_audience import ESTIMATE, FakeClient
from tests.test_ledger import seed_sponsors, tiktok_post
from tests.test_youtube import CHANNEL, FIXTURES, Recorder

TikTokFetch = Callable[..., list[IngestedPost]]


def tiktok_posts() -> list[IngestedPost]:
    """Ten posts, the newest a paid Glovo post that Layer 1 finds."""
    posts = [tiktok_post("paid", "Comandă pe Glovo #ad")]
    posts += [
        tiktok_post(f"t{i}", f"Clip {i}", posted_at=f"2026-11-{i + 10:02d}T10:00:00+00:00")
        for i in range(1, 10)
    ]
    return posts


def no_cover(*args: object, **kwargs: object) -> None:
    """Stands in for `ledger.evidence_image`: no network."""


def no_profile(*args: object, **kwargs: object) -> None:
    """Stands in for `indexing.build_content_profile`: no model call."""


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()
    monkeypatch.setattr(ledger, "evidence_image", no_cover)
    # The content profile step has its own tests (test_content_profile.py): here it makes no
    # model call, so the audience fakes see only the audience prompt.
    monkeypatch.setattr(indexing, "build_content_profile", no_profile)


@pytest.fixture
def set_tiktok(monkeypatch: pytest.MonkeyPatch) -> Callable[[TikTokFetch], None]:
    def install(fake: TikTokFetch) -> None:
        monkeypatch.setattr(ingest, "latest_posts", fake)

    install(lambda *args, **kwargs: tiktok_posts())
    return install


def deps(status: int = 200, token: str | None = "TOKEN") -> IndexDeps:
    recorder = Recorder(None if status == 200 else (lambda _: httpx2.Response(status)))
    return IndexDeps(YouTubeClient("KEY", recorder.client()), token)


def creator(conn: sqlite3.Connection, org: Organization, **handles: str) -> int:
    data = CreatorCreate.model_validate({"name": "Ana", **handles})
    created, _ = add_creator(conn, org.id, data)
    return created.id


def row(conn: sqlite3.Connection, creator_id: int) -> sqlite3.Row:
    return conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()


def items(conn: sqlite3.Connection, creator_id: int, platform: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM content_items WHERE creator_id = ? AND platform = ?",
        (creator_id, platform),
    ).fetchone()[0]


BOTH = {"youtube_channel_id": CHANNEL, "tiktok_handle": "@ana"}


@pytest.mark.usefixtures("set_tiktok")
def test_youtube_and_tiktok_reach_ready_with_posts(  # AC 2, AC 3
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    cid = creator(conn, org, **BOTH)
    index_creators(org.id, [cid], deps())
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == ("ready", None)
    assert (items(conn, cid, "youtube"), items(conn, cid, "tiktok")) == (10, 10)
    assert after["median_views_10"] is not None
    assert after["comments_to_views"] is not None
    exposure = conn.execute(
        "SELECT brand, detector FROM brand_exposures WHERE creator_id = ?", (cid,)
    ).fetchone()
    assert (exposure["brand"], exposure["detector"]) == ("Glovo", "layer1_text")


def test_ready_before_tiktok_runs(  # AC 3
    conn: sqlite3.Connection, org: Organization, set_tiktok: Callable[[TikTokFetch], None]
) -> None:
    cid = creator(conn, org, **BOTH)
    seen: list[tuple[str, int]] = []

    def fake(*args: object, **kwargs: object) -> list[IngestedPost]:
        seen.append((row(conn, cid)["index_status"], items(conn, cid, "youtube")))
        return tiktok_posts()

    set_tiktok(fake)
    index_creators(org.id, [cid], deps())
    assert seen == [("ready", 10)]


def test_tiktok_failure_keeps_ready_with_note(  # AC 3
    conn: sqlite3.Connection, org: Organization, set_tiktok: Callable[[TikTokFetch], None]
) -> None:
    def fail(*args: object, **kwargs: object) -> list[IngestedPost]:
        raise ApifyError("actor returned 502")

    set_tiktok(fail)
    cid = creator(conn, org, **BOTH)
    index_creators(org.id, [cid], deps())
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == ("ready", "TikTok: actor returned 502")
    assert items(conn, cid, "youtube") == 10


def test_youtube_failure_still_tries_tiktok(  # AC 2, S1
    conn: sqlite3.Connection, org: Organization, set_tiktok: Callable[[TikTokFetch], None]
) -> None:
    calls: list[object] = []
    set_tiktok(lambda *args, **kwargs: calls.append(args) or tiktok_posts())
    cid = creator(conn, org, **BOTH)
    index_creators(org.id, [cid], deps(status=500))
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == (
        "ready",
        "YouTube: channels returned 500",
    )
    assert len(calls) == 1 and items(conn, cid, "tiktok") == 10


def test_both_platforms_failing_is_failed_with_both_reasons(  # AC 2, S1
    conn: sqlite3.Connection, org: Organization, set_tiktok: Callable[[TikTokFetch], None]
) -> None:
    def fail(*args: object, **kwargs: object) -> list[IngestedPost]:
        raise ApifyError("actor returned 502")

    set_tiktok(fail)
    cid = creator(conn, org, **BOTH)
    index_creators(org.id, [cid], deps(status=500))
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == (
        "failed",
        "YouTube: channels returned 500; TikTok: actor returned 502",
    )


def test_no_write_lock_is_held_during_cover_download(  # I2
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_sponsors(conn, org.id)
    cid = creator(conn, org, tiktok_handle="@ana")
    posts = [
        tiktok_post("a", "Comandă pe Glovo #ad"),
        tiktok_post("b", "Comandă pe Glovo #ad", posted_at="2026-11-02T10:00:00+00:00"),
    ]

    def fake(*args: object, **kwargs: object) -> list[IngestedPost]:
        return posts

    monkeypatch.setattr(ingest, "latest_posts", fake)
    writes: list[bool] = []

    def download(*args: object, **kwargs: object) -> None:
        other = connect()
        try:
            other.execute("PRAGMA busy_timeout = 0")
            other.execute("UPDATE creators SET notes = 'x' WHERE id = ?", (cid,))
            other.commit()
            writes.append(True)
        finally:
            other.close()

    monkeypatch.setattr(ledger, "evidence_image", download)
    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))
    assert writes == [True, True]
    assert row(conn, cid)["index_status"] == "ready"


def test_unknown_handle_is_failed_with_reason(conn: sqlite3.Connection, org: Organization) -> None:
    recorder = Recorder(lambda _: httpx2.Response(200, json={"items": []}))
    cid = creator(conn, org, youtube_handle="@nobody")
    index_creators(org.id, [cid], IndexDeps(YouTubeClient("KEY", recorder.client()), None))
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == (
        "failed",
        "no YouTube channel has the handle @nobody",
    )


@pytest.mark.usefixtures("set_tiktok")
def test_tiktok_only_creator_reaches_ready(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org, tiktok_handle="@ana")
    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))
    assert row(conn, cid)["index_status"] == "ready"
    assert items(conn, cid, "tiktok") == 10


def test_no_handle_is_failed(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org)
    index_creators(org.id, [cid], IndexDeps(None, None))
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == (
        "failed",
        "No YouTube, TikTok or Instagram handle",
    )


@pytest.mark.usefixtures("set_tiktok")
def test_unexpected_error_is_failed_not_stuck(  # AC 4
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(conn: sqlite3.Connection, creator_id: int) -> tuple[int | None, float | None]:
        raise RuntimeError()

    monkeypatch.setattr(indexing, "refresh_creator_metrics", boom)
    assert content.refresh_creator_metrics is not boom
    cid = creator(conn, org, **BOTH)
    index_creators(org.id, [cid], deps())
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == (
        "failed",
        "YouTube: RuntimeError; TikTok: RuntimeError",
    )
    assert claim(cid)
    release(cid)


@pytest.mark.usefixtures("set_tiktok")
def test_claimed_creator_is_skipped(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org, **BOTH)
    assert claim(cid)
    try:
        assert not claim(cid)
        index_creators(org.id, [cid], deps())
        assert row(conn, cid)["index_status"] == "pending"
    finally:
        release(cid)


@pytest.mark.usefixtures("set_tiktok")
def test_other_org_creator_is_ignored(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org, **BOTH)
    index_creator(org.id + 1, cid, deps())
    assert row(conn, cid)["index_status"] == "pending"
    assert claim(cid)
    release(cid)


def test_sweep_interrupted(conn: sqlite3.Connection, org: Organization) -> None:  # AC 4, I1
    ids: dict[str, int] = {}
    for status in ("pending", "indexing", "ready", "failed"):
        created, _ = add_creator(
            conn, org.id, CreatorCreate(name=status, tiktok_handle=f"@{status}")
        )
        conn.execute("UPDATE creators SET index_status = ? WHERE id = ?", (status, created.id))
        ids[status] = created.id
    seeded, _ = add_creator(conn, org.id, CreatorCreate(name="seeded"))
    conn.commit()
    assert sweep_interrupted(conn) == 2
    for status in ("pending", "indexing"):
        swept = row(conn, ids[status])
        assert (swept["index_status"], swept["index_error"]) == ("failed", RESTARTED)
    for status in ("ready", "failed"):
        assert row(conn, ids[status])["index_status"] == status
    assert row(conn, seeded.id)["index_status"] == "pending"  # seeded, no handle: by design


def test_startup_sweeps_interrupted_runs(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org, tiktok_handle="@ana")
    conn.execute("UPDATE creators SET index_status = 'indexing' WHERE id = ?", (cid,))
    conn.commit()
    with TestClient(app):
        pass
    assert (row(conn, cid)["index_status"], row(conn, cid)["index_error"]) == ("failed", RESTARTED)


# --- The audience of a creator added on demand (#17) -------------------------------------

THREADS = (FIXTURES / "comment_threads.json").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def no_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The picture step (#207) makes no request in these tests; its own tests put it back."""

    def none(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(indexing, "ensure_picture", none)


@pytest.fixture(autouse=True)
def chroma(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        indexing,
        "comments_collection",
        lambda: comments_collection(tmp_path / "chroma", FakeEmbedding()),
    )


def use_llm(monkeypatch: pytest.MonkeyPatch, fake: FakeClient) -> None:
    def client_for(tier: llm.Tier) -> FakeClient:
        return fake

    monkeypatch.setattr(llm, "client_for", client_for)


def deps_with_comments() -> IndexDeps:
    base = Recorder()

    def serve(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/commentThreads"):
            video = request.url.params["videoId"]
            return httpx2.Response(200, text=THREADS.replace("Ugthread", f"{video}-"))
        return base(request)

    return IndexDeps(YouTubeClient("KEY", Recorder(serve).client()), "TOKEN")


def test_on_demand_creator_gets_audience(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeClient()
    use_llm(monkeypatch, fake)
    cid = creator(conn, org, youtube_channel_id=CHANNEL)
    index_creators(org.id, [cid], deps_with_comments())
    after = row(conn, cid)
    assert after["index_status"] == "ready"
    assert after["estimated_audience_json"] is not None
    assert after["audience_source"] == "estimated"
    assert len(fake.users) == 1


def test_audience_failure_keeps_ready(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = dict(ESTIMATE, age_band_shares={"12-15": 1.0})
    use_llm(monkeypatch, FakeClient(bad, bad))
    cid = creator(conn, org, youtube_channel_id=CHANNEL)
    index_creators(org.id, [cid], deps_with_comments())
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == ("ready", None)
    assert after["estimated_audience_json"] is None


@pytest.mark.usefixtures("set_tiktok")
def test_tiktok_only_creator_gets_no_audience_run(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeClient()
    use_llm(monkeypatch, fake)
    cid = creator(conn, org, tiktok_handle="@ana")
    index_creators(org.id, [cid], deps_with_comments())
    assert row(conn, cid)["index_status"] == "ready"
    assert fake.users == []


def _instagram_file(handle: str, items: list[dict[str, object]] | str) -> Path:
    path = instagram_import_path(handle)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(items if isinstance(items, str) else json.dumps(items), encoding="utf-8")
    return path


def _instagram_item(code: str = "DdIG010") -> dict[str, object]:
    return {
        "shortCode": code,
        "url": f"https://www.instagram.com/p/{code}/",
        "caption": "Cu Pepsi",
        "timestamp": "2026-12-01T10:00:00.000Z",
        "paidPartnershipLabel": True,
    }


def test_instagram_only_creator_is_indexed(  # I3
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    seed_sponsors(conn, org.id)
    _instagram_file("@ana_ig", [_instagram_item()])
    cid = creator(conn, org, instagram_handle="@ana_ig")
    index_creators(org.id, [cid], IndexDeps(None, None))
    after = row(conn, cid)
    assert (after["index_status"], after["index_error"]) == ("ready", None)
    assert items(conn, cid, "instagram") == 1
    paid = conn.execute("SELECT brand, exposure_type FROM brand_exposures").fetchall()
    assert [tuple(r) for r in paid] == [("Pepsi", "paid_ad")]


def test_instagram_only_without_file_is_ready(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    cid = creator(conn, org, instagram_handle="@nofile")
    index_creators(org.id, [cid], IndexDeps(None, None))
    assert row(conn, cid)["index_status"] == "ready"
    assert items(conn, cid, "instagram") == 0


def test_instagram_malformed_file_is_noted_not_failed(  # S4
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    _instagram_file("@bad_ig", '[{"shortCode": "x"')
    cid = creator(conn, org, instagram_handle="@bad_ig")
    index_creators(org.id, [cid], IndexDeps(None, None))
    after = row(conn, cid)
    assert after["index_status"] == "ready"
    assert "not valid JSON" in after["index_error"]


@pytest.mark.usefixtures("set_tiktok")
def test_instagram_added_to_tiktok_creator(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    _instagram_file("@both_ig", [_instagram_item("DdIG011")])
    cid = creator(conn, org, tiktok_handle="@ana", instagram_handle="@both_ig")
    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))
    assert row(conn, cid)["index_status"] == "ready"
    assert items(conn, cid, "tiktok") == 10
    assert items(conn, cid, "instagram") == 1


def test_needs_index_counts_instagram_handle(conn: sqlite3.Connection, org: Organization) -> None:
    cid = creator(conn, org, instagram_handle="@only_ig")
    assert needs_index(conn, org.id, [cid]) == [cid]


@pytest.mark.usefixtures("set_tiktok")
def test_indexing_stores_the_picture(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def fake(conn: sqlite3.Connection, creator: sqlite3.Row, *args: object, **kwargs: object):
        seen.append(creator["id"])
        return None

    monkeypatch.setattr(indexing, "ensure_picture", fake)
    cid = creator(conn, org, tiktok_handle="@ana")
    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))
    assert seen == [cid]


@pytest.mark.usefixtures("set_tiktok")
def test_picture_failure_keeps_the_index_status(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(indexing, "ensure_picture", boom)
    cid = creator(conn, org, tiktok_handle="@ana")
    index_creators(org.id, [cid], IndexDeps(None, "TOKEN"))
    row = conn.execute("SELECT index_status FROM creators WHERE id = ?", (cid,)).fetchone()
    assert row["index_status"] == "ready"
