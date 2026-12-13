import asyncio
import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest

from app.config import data_dir
from app.graphs import url_analysis
from app.graphs.url_analysis import AnalyzeDeps, run_url_analysis
from app.models.schemas import CreatorCreate, Organization, RunEvent, SponsorCreate, UrlAnalysis
from app.services import contact_sheet
from app.services.cache import JsonValue
from app.services.llm import LlmError
from app.services.media import video_rel_path
from app.services.orgs import add_creator, add_sponsor
from app.services.post_url import parse_post_url
from app.services.tiktok_apify import TikTokPost
from app.services.tiktok_apify import fetch_post as real_fetch_post
from app.services.url_analysis import load_analysis, load_poster
from tests.analyze_fakes import (
    TIKTOK_URL,
    YOUTUBE_URL,
    Captions,
    FakeAdModel,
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
    assert steps[2] == "detect_text" and steps[-1] == "save_analysis"
    assert set(steps[3:5]) == {"detect_audio_mentions", "detect_ad"}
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
        "detect_ad",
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


BRAND_X_SPEECH: dict[str, JsonValue] = {
    "brand": "Brand X",
    "kind": "promotional",
    "evidence": [
        {
            "source": "speech",
            "quote": "folositi codul brand x pentru reducere",
            "timestamp_sec": 70,
        }
    ],
}


def _result(conn: sqlite3.Connection, events: list[RunEvent]) -> UrlAnalysis:
    assert events[-1].step == "save_analysis" and events[-1].status == "done"
    assert events[-1].result_id is not None
    analysis = load_analysis(conn, events[-1].result_id)
    assert analysis is not None
    return analysis


def _counts(conn: sqlite3.Connection) -> list[int]:
    tables = ("content_items", "brand_exposures", "sponsor_catalog")
    return [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables]


def test_youtube_ad_check_finds_a_brand_outside_the_catalog(
    conn: sqlite3.Connection, org: Organization
) -> None:
    model = FakeAdModel([BRAND_X_SPEECH])
    deps = analyze_deps(youtube_client=youtube("UC-not-roster"), ad_model=model)
    analysis = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert analysis.ad is not None and model.calls == 1
    by_name = {b.brand: b for b in analysis.ad.brands}
    assert by_name["Brand X"].in_catalog is False
    assert by_name["Red Bull"].kind == "disclosed"  # Layer 1 and Layer 2, merged in
    assert analysis.ad.verdict == "ad" and analysis.on_roster is False


def test_ad_step_detail_names_brands_outside_the_catalog(
    conn: sqlite3.Connection, org: Organization
) -> None:
    deps = analyze_deps(ad_model=FakeAdModel([BRAND_X_SPEECH]))
    events = run(org.id, YOUTUBE_URL, deps)
    done = next(e for e in events if e.step == "detect_ad" and e.status == "done")
    assert done.detail == "Ad for Brand X (not in catalog)"


def test_failed_ad_check_is_a_note(conn: sqlite3.Connection, org: Organization) -> None:
    events = run(org.id, YOUTUBE_URL, analyze_deps(ad_model=FailingModel()))
    done = next(e for e in events if e.step == "detect_ad" and e.status == "done")
    assert done.detail == "Ad check failed: quota used up"
    analysis = _result(conn, events)
    assert analysis.ad is None and [m.brand for m in analysis.audio_mentions] == ["Red Bull"]


def test_audio_and_ad_both_fail_in_one_run(conn: sqlite3.Connection, org: Organization) -> None:
    deps = analyze_deps(ad_model=FailingModel())
    deps = replace(deps, audio=replace(deps.audio, client=FailingModel()))
    analysis = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert analysis.ad is None and analysis.audio_mentions == []


def test_non_roster_post_writes_nothing(conn: sqlite3.Connection, org: Organization) -> None:
    before = _counts(conn)
    deps = analyze_deps(
        youtube_client=youtube("UC-not-roster"), ad_model=FakeAdModel([BRAND_X_SPEECH])
    )
    _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert _counts(conn) == before


def test_roster_post_is_marked_on_roster(conn: sqlite3.Connection, org: Organization) -> None:
    _roster(conn, org.id)
    analysis = _result(conn, run(org.id, YOUTUBE_URL, analyze_deps()))
    assert analysis.on_roster is True
    assert (
        conn.execute("SELECT COUNT(*) FROM sponsor_catalog WHERE brand = 'Brand X'").fetchone()[0]
        == 0
    )


def test_tiktok_ad_check_sees_the_contact_sheet(
    conn: sqlite3.Connection, org: Organization
) -> None:
    model = FakeAdModel(
        [
            {
                "brand": "Coca-Cola",
                "kind": "promotional",
                "evidence": [{"source": "screen", "quote": "Coca-Cola", "tile_index": 4}],
            }
        ]
    )
    analysis = _result(conn, run(org.id, TIKTOK_URL, analyze_deps(ad_model=model)))
    assert analysis.ad is not None
    coke = next(b for b in analysis.ad.brands if b.brand == "Coca-Cola")
    assert coke.evidence[-1].tile_index == 4


ELFI_LINES: JsonValue = {
    "language": "ro",
    "lines": [
        {"start": 2.0, "text": "salut tuturor"},
        {"start": 100.0, "text": "multumim elfie pentru sustinere"},
    ],
}
ELFI_SPOKEN: dict[str, JsonValue] = {
    "brand": "Elfi",
    "kind": "disclosed",
    "evidence": [
        {"source": "speech", "quote": "multumim elfie pentru sustinere", "timestamp_sec": 100}
    ],
}


def _elfi_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT exposure_type, timestamp_sec FROM brand_exposures WHERE brand = 'Elfi'"
    ).fetchall()


def test_added_sponsor_gets_a_ledger_row_from_a_spoken_spelling(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """The re-run after "Add as roster sponsor": the caption says "elfie", the new sponsor's
    term is "Elfi", so Layer 2 never sees the chunk; the ad check's checked quote writes the row."""
    _roster(conn, org.id)
    deps = analyze_deps(captions=Captions(ELFI_LINES), ad_model=FakeAdModel([ELFI_SPOKEN]))
    first = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert first.ad is not None and _elfi_rows(conn) == []
    assert {b.brand: b.in_catalog for b in first.ad.brands}["Elfi"] is False

    add_sponsor(conn, org.id, SponsorCreate(brand="Elfi", category="food_delivery"))
    again = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert again.ad is not None
    assert {b.brand: b.in_catalog for b in again.ad.brands}["Elfi"] is True
    rows = _elfi_rows(conn)
    assert [(r["exposure_type"], r["timestamp_sec"]) for r in rows] == [("paid_ad", 100)]
    assert [e.brand for e in again.exposures if e.brand == "Elfi"] == ["Elfi"]


def test_added_sponsor_on_a_non_roster_post_still_writes_nothing(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Elfi", category="food_delivery"))
    before = _counts(conn)
    deps = analyze_deps(
        youtube_client=youtube("UC-not-roster"),
        captions=Captions(ELFI_LINES),
        ad_model=FakeAdModel([ELFI_SPOKEN]),
    )
    _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert _counts(conn) == before and _elfi_rows(conn) == []


def test_market_brand_is_in_the_catalog_but_not_a_roster_sponsor(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """Red Bull is a seeded market brand: not in the roster until it is added by hand."""
    deps = analyze_deps(youtube_client=youtube("UC-not-roster"))
    analysis = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert analysis.ad is not None
    red_bull = next(b for b in analysis.ad.brands if b.brand == "Red Bull")
    assert (red_bull.in_catalog, red_bull.is_roster) == (True, False)

    conn.execute(
        "UPDATE sponsor_catalog SET added_by_user = 1 WHERE org_id = ? AND brand = 'Red Bull'",
        (org.id,),
    )
    conn.commit()
    analysis = _result(conn, run(org.id, YOUTUBE_URL, deps))
    assert analysis.ad is not None
    red_bull = next(b for b in analysis.ad.brands if b.brand == "Red Bull")
    assert (red_bull.in_catalog, red_bull.is_roster) == (True, True)


def test_youtube_run_saves_the_channel_as_poster(
    conn: sqlite3.Connection, org: Organization
) -> None:
    events = run(org.id, YOUTUBE_URL, analyze_deps(youtube_client=youtube("UC-not-roster")))
    assert events[-1].result_id is not None
    poster = load_poster(conn, events[-1].result_id)
    assert poster is not None
    assert (poster.name, poster.channel_id, poster.handle) == (
        "Test Channel",
        "UC-not-roster",
        None,
    )
    assert poster.post.platform == "youtube"


def test_tiktok_run_saves_the_handle_as_poster(conn: sqlite3.Connection, org: Organization) -> None:
    events = run(org.id, TIKTOK_URL, analyze_deps())
    assert events[-1].result_id is not None
    poster = load_poster(conn, events[-1].result_id)
    assert poster is not None
    assert (poster.name, poster.channel_id, poster.handle) == ("mara.stan", None, "mara.stan")
