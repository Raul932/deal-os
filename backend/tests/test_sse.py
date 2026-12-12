import asyncio
import json
import time
from typing import Any, TypedDict

import httpx2
import pytest
from fastapi.testclient import TestClient
from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]

from app.config import MOCKS_DIR
from app.graphs.events import Update, step, stream_events
from app.models.schemas import Organization, RunEvent, UrlAnalysis

PARSED_BRIEF = json.loads((MOCKS_DIR / "parsed_brief.json").read_text(encoding="utf-8"))

SSE_CASES: list[tuple[str, str, str, dict[str, Any]]] = [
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


class SlowState(TypedDict, total=False):
    done: bool


def test_stream_events_honours_timeout() -> None:
    def slow(state: SlowState) -> Update:
        time.sleep(0.2)
        return {"done": True}

    graph = StateGraph(SlowState)
    graph.add_node("slow", step("slow", slow, lambda s, u: "slept"))  # pyright: ignore[reportUnknownMemberType]
    graph.add_edge(START, "slow")
    graph.add_edge("slow", END)
    compiled = graph.compile()  # pyright: ignore[reportUnknownMemberType]

    async def collect() -> list[RunEvent]:
        return [e async for e in stream_events(compiled, {}, timeout_s=0.05)]

    events = asyncio.run(collect())
    assert events[-1].step == "run" and events[-1].status == "error"
    assert events[-1].detail == "The run took longer than 0.05 s"
