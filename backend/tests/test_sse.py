import asyncio
import json
import time
from typing import Any, TypedDict

import httpx2
from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]

from app.config import MOCKS_DIR
from app.graphs.events import Update, step, stream_events
from app.models.schemas import RunEvent

PARSED_BRIEF = json.loads((MOCKS_DIR / "parsed_brief.json").read_text(encoding="utf-8"))

# Every SSE endpoint is real now; each has its own test file. Kept for test_contract.
SSE_CASES: list[tuple[str, str, str, dict[str, Any]]] = []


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
