import json
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import MOCKS_DIR
from app.models.schemas import Organization, UrlAnalysis

PARSED_BRIEF = json.loads((MOCKS_DIR / "parsed_brief.json").read_text(encoding="utf-8"))

SSE_CASES: list[tuple[str, str, str, dict[str, Any]]] = [
    ("/api/briefs/run", "/api/briefs/run", "events_brief_run", {"json": {"brief": PARSED_BRIEF}}),
    (
        "/api/productions/1/analyze",
        "/api/productions/{production_id}/analyze",
        "events_production_analyze",
        {},
    ),
    (
        "/api/radar/opportunities/1/build",
        "/api/radar/opportunities/{opportunity_id}/build",
        "events_radar_build",
        {},
    ),
    (
        "/api/analyze-url",
        "/api/analyze-url",
        "events_analyze_url",
        {"json": {"url": "https://example.com/mock/video/1"}},
    ),
]


def read_events(response: httpx2.Response) -> list[dict[str, Any]]:
    """Each event is a block of lines separated by a blank line, with one `data:` line."""
    body = "".join(response.iter_text()).replace("\r\n", "\n")
    events: list[dict[str, Any]] = []
    for block in body.split("\n\n"):
        data = [line for line in block.split("\n") if line.startswith("data:")]
        if not data:
            continue
        assert len(data) == 1, block
        events.append(json.loads(data[0].removeprefix("data:").strip()))
    return events


@pytest.mark.parametrize(("path", "template", "fixture", "kwargs"), SSE_CASES)
def test_stream_has_step_status_detail_and_ends_with_the_id(
    client: TestClient,
    org_headers: dict[str, str],
    path: str,
    template: str,
    fixture: str,
    kwargs: dict[str, Any],
) -> None:  # AC 2
    with client.stream("POST", path, headers=org_headers, **kwargs) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = read_events(r)
    expected = json.loads((MOCKS_DIR / f"{fixture}.json").read_text(encoding="utf-8"))
    assert len(events) == len(expected)
    assert all({"step", "status", "detail"} <= set(e) for e in events)
    assert events[-1]["result_id"] == 1 and events[-1]["status"] == "done"
    assert all(e["result_id"] is None for e in events[:-1])


def test_analyze_url_stream_ends_with_the_analysis(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    with client.stream(
        "POST",
        "/api/analyze-url",
        headers=org_headers,
        json={"url": "https://example.com/mock/video/1"},
    ) as r:
        events = read_events(r)
    UrlAnalysis.model_validate(events[-1]["result"])


@pytest.mark.parametrize(("path", "template", "fixture", "kwargs"), SSE_CASES)
def test_stream_needs_the_org_header(
    client: TestClient,
    org: Organization,
    path: str,
    template: str,
    fixture: str,
    kwargs: dict[str, Any],
) -> None:  # AC 9
    assert client.post(path, **kwargs).status_code == 400
    assert client.post(path, headers={"X-Org-Id": "9999"}, **kwargs).status_code == 404


def test_oauth_start_redirects_to_the_callback(client: TestClient) -> None:
    r = client.get("/api/connect/youtube/start", params={"creator_id": 3}, follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/api/connect/youtube/callback?code=mock&state=3"


def test_oauth_callback_redirects_to_the_profile(client: TestClient) -> None:
    r = client.get(
        "/api/connect/youtube/callback",
        params={"code": "mock", "state": "3"},
        follow_redirects=False,
    )
    assert r.status_code == 307
    assert r.headers["location"] == "http://localhost:3000/creators/3?connected=youtube"
