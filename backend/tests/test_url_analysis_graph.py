import asyncio
import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest

from app.config import data_dir
from app.graphs import url_analysis
from app.graphs.url_analysis import AnalyzeDeps, run_url_analysis
from app.models.schemas import CreatorCreate, Organization, RunEvent
from app.services import contact_sheet
from app.services.cache import JsonValue
from app.services.llm import LlmError
from app.services.media import video_rel_path
from app.services.orgs import add_creator
from app.services.post_url import parse_post_url
from app.services.tiktok_apify import TikTokPost
from app.services.tiktok_apify import fetch_post as real_fetch_post
from app.services.url_analysis import load_analysis
from tests.analyze_fakes import (
    TIKTOK_URL,
    YOUTUBE_URL,
    Captions,
    FakeModel,
    analyze_deps,
    youtube,
)
from tests.test_ledger import seed_sponsors

MEDIA = "http://testserver/"


@pytest.fixture(autouse=True)
def sponsors(conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_sponsors(conn, org.id)

    def which(name: str) -> str:
        return f"/bin/{name}"

    monkeypatch.setattr(contact_sheet.shutil, "which", which)


def run(org_id: int, url: str, deps: AnalyzeDeps) -> list[RunEvent]:
    async def collect(events: AsyncIterator[RunEvent]) -> list[RunEvent]:
        return [e async for e in events]

    return asyncio.run(collect(run_url_analysis(org_id, parse_post_url(url), deps, MEDIA)))


def done_steps(events: list[RunEvent]) -> list[str]:
    return [e.step for e in events if e.status == "done"]


def test_youtube_run_steps(conn: sqlite3.Connection, org: Organization) -> None:
    events = run(org.id, YOUTUBE_URL, analyze_deps(youtube_client=youtube("UC-not-roster")))
    steps = done_steps(events)
    assert set(steps[:2]) == {"fetch_metadata", "fetch_transcript"}
    assert steps[2:] == ["detect_text", "detect_audio_mentions", "save_analysis"]
    last = events[-1]
    assert last.step == "save_analysis" and last.result_id is not None
    assert all(e.result_id is None for e in events[:-1])
    analysis = load_analysis(conn, last.result_id)
    assert analysis is not None
    assert analysis.platform == "youtube" and analysis.url == YOUTUBE_URL
    assert analysis.transcript and analysis.transcript[0].start_sec == 0
    assert [m.brand for m in analysis.audio_mentions] == ["Red Bull"]
    assert [t.brand for t in analysis.text_detections] == ["Red Bull"]
    assert analysis.exposures == []
    assert conn.execute("SELECT COUNT(*) FROM brand_exposures").fetchone()[0] == 0


def test_youtube_without_captions_finishes(conn: sqlite3.Connection, org: Organization) -> None:
    model = FakeModel([])
    events = run(org.id, YOUTUBE_URL, analyze_deps(captions=Captions(None), model=model))
    assert events[-1].step == "save_analysis" and events[-1].status == "done"
    transcript_done = next(e for e in events if e.step == "fetch_transcript" and e.status == "done")
    assert "No transcript" in transcript_done.detail
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None and analysis.transcript == [] and analysis.audio_mentions == []
    assert model.calls == 0


def test_youtube_missing_video_errors(org: Organization) -> None:
    events = run(org.id, YOUTUBE_URL, analyze_deps(youtube_client=youtube(missing=True)))
    assert events[-1].step == "fetch_metadata" and events[-1].status == "error"
    assert events[-1].detail == "Video not found or private"


def test_tiktok_run_steps(conn: sqlite3.Connection, org: Organization) -> None:
    events = run(org.id, TIKTOK_URL, analyze_deps())
    assert done_steps(events) == [
        "fetch_metadata",
        "detect_text",
        "build_contact_sheet",
        "detect_visual_brands",
        "save_analysis",
    ]
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None and analysis.platform == "tiktok"
    assert analysis.contact_sheet_url is not None
    assert analysis.contact_sheet_url.startswith(MEDIA + "media/sheets/")
    assert [v.brand for v in analysis.visual_detections] == ["Coca-Cola"]
    assert [t.brand for t in analysis.text_detections] == ["Red Bull"]
    assert analysis.exposures == []


def test_tiktok_without_token_errors(org: Organization) -> None:
    events = run(org.id, TIKTOK_URL, analyze_deps(tiktok_token=None))
    assert events[-1].step == "fetch_metadata" and events[-1].status == "error"
    assert "APIFY_TOKEN" in events[-1].detail


def _roster(conn: sqlite3.Connection, org_id: int) -> int:
    creator, _ = add_creator(conn, org_id, CreatorCreate(name="Mara"))
    conn.execute(
        "UPDATE creators SET youtube_channel_id = 'UC1', tiktok_handle = 'mara.stan' WHERE id = ?",
        (creator.id,),
    )
    conn.commit()
    return creator.id


def test_roster_url_writes_ledger(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _roster(conn, org.id)
    events = run(org.id, YOUTUBE_URL, analyze_deps())
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None
    assert {(e.brand, e.creator_id) for e in analysis.exposures} == {("Red Bull", cid)}
    assert len(analysis.exposures) == 2  # Layer 1 and Layer 2


def test_roster_tiktok_writes_visual_rows(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _roster(conn, org.id)
    events = run(org.id, TIKTOK_URL, analyze_deps())
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None
    assert {(e.brand, e.exposure_type) for e in analysis.exposures} == {
        ("Red Bull", "paid_ad"),
        ("Coca-Cola", "organic_visual"),
    }
    assert all(e.creator_id == cid for e in analysis.exposures)


class FailingModel:
    @property
    def model_id(self) -> str:
        return "failing"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise LlmError("quota used up")


def test_failed_audio_step_keeps_the_earlier_results(
    conn: sqlite3.Connection, org: Organization
) -> None:
    deps = analyze_deps()
    deps = replace(deps, audio=replace(deps.audio, client=FailingModel()))
    events = run(org.id, YOUTUBE_URL, deps)
    audio = next(e for e in events if e.step == "detect_audio_mentions" and e.status == "done")
    assert "quota used up" in audio.detail
    assert events[-1].step == "save_analysis" and events[-1].status == "done"
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None and analysis.audio_mentions == []
    assert [t.brand for t in analysis.text_detections] == ["Red Bull"]


def test_failed_sheet_keeps_the_earlier_results(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slideshow(*args: object, **kwargs: object) -> str:
        return "photo slideshow, no video"

    monkeypatch.setattr(url_analysis, "sheet_for", slideshow)
    events = run(org.id, TIKTOK_URL, analyze_deps())
    sheet = next(e for e in events if e.step == "build_contact_sheet" and e.status == "done")
    assert "photo slideshow" in sheet.detail
    assert events[-1].step == "save_analysis" and events[-1].status == "done"
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None and analysis.contact_sheet_url is None
    assert [t.brand for t in analysis.text_detections] == ["Red Bull"]
    assert analysis.visual_detections == []


def test_failed_vision_keeps_the_earlier_results(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise LlmError("vision down")

    monkeypatch.setattr(url_analysis, "find_visual", broken)
    events = run(org.id, TIKTOK_URL, analyze_deps())
    visual = next(e for e in events if e.step == "detect_visual_brands" and e.status == "done")
    assert "vision down" in visual.detail
    assert events[-1].step == "save_analysis" and events[-1].status == "done"
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None and analysis.contact_sheet_url is not None
    assert analysis.visual_detections == []


def test_video_from_another_host_is_not_downloaded(
    org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*args: object, **kwargs: object) -> object:
        raise AssertionError("yt-dlp must not run for a foreign host")

    monkeypatch.setattr(url_analysis, "sheet_for", never)
    monkeypatch.setattr(url_analysis, "fetch_post", _foreign_post)
    events = run(org.id, TIKTOK_URL, analyze_deps())
    sheet = next(e for e in events if e.step == "build_contact_sheet" and e.status == "done")
    assert "not a TikTok host" in sheet.detail
    assert events[-1].step == "save_analysis"


def _foreign_post(url: str, token: str | None, http: object) -> TikTokPost:
    found = real_fetch_post(url, token, http)  # pyright: ignore[reportArgumentType]
    assert found is not None
    return replace(
        found, post=found.post.model_copy(update={"url": "http://169.254.169.254/x.mp4"})
    )


def test_the_mp4_is_deleted_after_the_sheet(
    org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = data_dir() / video_rel_path("7312345678901234567")
    path.parent.mkdir(parents=True, exist_ok=True)

    def make(*args: object, **kwargs: object) -> str:
        path.write_bytes(b"mp4")
        return "no sheet"

    monkeypatch.setattr(url_analysis, "sheet_for", make)
    run(org.id, TIKTOK_URL, analyze_deps())
    assert not path.exists()


def test_run_limit_is_above_the_calls_budget() -> None:
    assert url_analysis.TIKTOK_RUN_TIMEOUT_S > url_analysis.TOOL_CALLS_BUDGET_S
