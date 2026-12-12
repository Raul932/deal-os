import asyncio
import sqlite3
from collections.abc import AsyncIterator

import pytest

from app.graphs.url_analysis import AnalyzeDeps, run_url_analysis
from app.models.schemas import CreatorCreate, Organization, RunEvent
from app.services import contact_sheet
from app.services.orgs import add_creator
from app.services.post_url import parse_post_url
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
