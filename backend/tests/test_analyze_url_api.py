import logging
import sqlite3
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import analyze_url
from app.api.deps import analyze_deps
from app.main import app
from app.models.schemas import AnalyzeUrlEvent, Organization
from app.services import contact_sheet
from tests.analyze_fakes import VIDEO_ID, YOUTUBE_URL, youtube
from tests.analyze_fakes import analyze_deps as fake_deps
from tests.test_ledger import seed_sponsors
from tests.test_sse import read_events

MESSAGE = "Paste a YouTube or TikTok video link"


@pytest.fixture
def fakes(conn: sqlite3.Connection, org: Organization) -> Iterator[None]:
    seed_sponsors(conn, org.id)
    app.dependency_overrides[analyze_deps] = lambda: fake_deps()
    yield
    app.dependency_overrides.pop(analyze_deps, None)


@pytest.mark.parametrize(
    "url", ["https://www.tiktok.com/@mara.stan", "https://www.instagram.com/p/abc/", "nope"]
)
def test_rejects_other_urls(client: TestClient, org_headers: dict[str, str], url: str) -> None:
    r = client.post("/api/analyze-url", headers=org_headers, json={"url": url})
    assert r.status_code == 422
    assert r.json()["detail"] == MESSAGE
    assert not r.headers["content-type"].startswith("text/event-stream")


def test_requires_org(client: TestClient, org: Organization) -> None:
    body: dict[str, Any] = {"json": {"url": YOUTUBE_URL}}
    assert client.post("/api/analyze-url", **body).status_code == 400
    assert client.post("/api/analyze-url", headers={"X-Org-Id": "9999"}, **body).status_code == 404


def _stream(client: TestClient, headers: dict[str, str], url: str) -> list[AnalyzeUrlEvent]:
    with client.stream("POST", "/api/analyze-url", headers=headers, json={"url": url}) as r:
        assert r.status_code == 200
        return [AnalyzeUrlEvent.model_validate(e) for e in read_events(r)]


def test_youtube_stream_ends_with_result(
    client: TestClient, org_headers: dict[str, str], fakes: None
) -> None:
    events = _stream(client, org_headers, f"https://youtu.be/{VIDEO_ID}?t=42")
    last = events[-1]
    assert last.step == "save_analysis" and last.status == "done"
    assert all(e.result is None for e in events[:-1])
    assert last.result is not None and last.result.id == last.result_id
    assert last.result.url == YOUTUBE_URL
    assert [m.brand for m in last.result.audio_mentions] == ["Red Bull"]
    assert last.result.transcript


def test_tiktok_stream_ends_with_sheet(
    client: TestClient,
    org_headers: dict[str, str],
    fakes: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def which(name: str) -> str:
        return f"/bin/{name}"

    monkeypatch.setattr(contact_sheet.shutil, "which", which)
    url = "https://www.tiktok.com/@mara.stan/video/7312345678901234567"
    events = _stream(client, org_headers, url)
    assert [e.step for e in events if e.status == "done"] == [
        "fetch_metadata",
        "detect_text",
        "build_contact_sheet",
        "detect_visual_brands",
        "detect_ad",
        "save_analysis",
    ]
    result = events[-1].result
    assert result is not None and result.contact_sheet_url is not None
    assert result.contact_sheet_url.startswith("http://testserver/media/sheets/")
    assert result.visual_detections


def test_error_event_has_no_result(
    client: TestClient, org_headers: dict[str, str], conn: sqlite3.Connection, org: Organization
) -> None:

    app.dependency_overrides[analyze_deps] = lambda: fake_deps(youtube_client=youtube(missing=True))
    try:
        events = _stream(client, org_headers, YOUTUBE_URL)
    finally:
        app.dependency_overrides.pop(analyze_deps, None)
    assert events[-1].status == "error" and events[-1].result is None
    assert events[-1].detail == "Video not found or private"


def test_logs_duration(
    client: TestClient,
    org_headers: dict[str, str],
    fakes: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="app.analyze_url"):
        _stream(client, org_headers, YOUTUBE_URL)
    (line,) = [r.getMessage() for r in caplog.records if r.name == "app.analyze_url"]
    assert line.startswith(f"analyze-url youtube {VIDEO_ID} ")
    assert line.endswith(" s")
    float(line.split()[3])


def test_duration_line_reaches_the_console() -> None:

    app_log = logging.getLogger("app")
    assert app_log.handlers, "the app logger prints nowhere under uvicorn"
    assert logging.getLogger("app.analyze_url").isEnabledFor(logging.INFO)


def test_second_run_for_the_same_org_gets_429(
    client: TestClient, org_headers: dict[str, str], fakes: None
) -> None:
    analyze_url.running[org_headers_org_id(org_headers)] = time.monotonic()
    try:
        r = client.post("/api/analyze-url", headers=org_headers, json={"url": YOUTUBE_URL})
    finally:
        analyze_url.running.clear()
    assert r.status_code == 429
    assert r.json()["detail"] == analyze_url.BUSY_MESSAGE


def test_slot_is_freed_after_a_run_and_not_taken_by_a_rejected_link(
    client: TestClient, org_headers: dict[str, str], fakes: None
) -> None:
    bad = client.post("/api/analyze-url", headers=org_headers, json={"url": "nope"})
    assert bad.status_code == 422 and analyze_url.running == {}
    _stream(client, org_headers, YOUTUBE_URL)
    assert analyze_url.running == {}
    assert _stream(client, org_headers, YOUTUBE_URL)[-1].status == "done"


def org_headers_org_id(headers: dict[str, str]) -> int:
    return int(headers["X-Org-Id"])
