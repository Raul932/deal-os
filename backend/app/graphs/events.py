"""Run events for any graph: each step reports `running`, then `done` or `error`, through
LangGraph's custom stream, and `stream_events` turns a graph run into `RunEvent`s that always
end, whether the run succeeds, fails or hangs."""

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import suppress
from typing import Any, Protocol, TypeVar

from langgraph.config import get_stream_writer
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)

from app.models.schemas import RunEvent

RUN_TIMEOUT_S: float = 60

Update = dict[str, Any]
S = TypeVar("S", bound=Mapping[str, Any])
S_contra = TypeVar("S_contra", bound=Mapping[str, Any], contravariant=True)


class Node(Protocol[S_contra]):
    """A LangGraph node: LangGraph passes the state by the keyword `state`."""

    def __call__(self, state: S_contra) -> Update: ...


class StepFailed(Exception):
    """A step raised; its error event has already been sent."""


def step(
    name: str,
    fn: Callable[[S], Update],
    detail: Callable[[S, Update], str],
    result_id: Callable[[Update], int | None] | None = None,
) -> Node[S]:
    """Wraps a node: sends `running`, runs it, then sends `done` with `detail(state, update)`
    (and `result_id(update)`). An exception sends `error` with its message and becomes
    `StepFailed`, which ends the run."""

    def node(state: S) -> Update:
        write = get_stream_writer()
        write(RunEvent(step=name, status="running", detail=f"{name.replace('_', ' ')}…"))
        try:
            update = fn(state)
            event = RunEvent(
                step=name,
                status="done",
                detail=detail(state, update),
                result_id=result_id(update) if result_id else None,
            )
        except Exception as error:
            write(RunEvent(step=name, status="error", detail=str(error) or type(error).__name__))
            raise StepFailed(name) from error
        write(event)
        return update

    node.__name__ = name
    return node


async def stream_events(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    state: Mapping[str, Any],
    cancelled: threading.Event | None = None,
    timeout_s: float | None = None,
) -> AsyncIterator[RunEvent]:
    """The run's events, ending at the first `error`. The graph runs in its own task under
    `timeout_s` (default `RUN_TIMEOUT_S`), so a stuck step ends the stream with an error instead
    of hanging it. An exception outside a step becomes an error event on step `run`. When the
    producer ends (error, timeout or cancel) it sets `cancelled`, which a node still running in
    a thread
    checks before it writes anything."""
    queue: asyncio.Queue[RunEvent | None] = asyncio.Queue()

    limit = RUN_TIMEOUT_S if timeout_s is None else timeout_s

    async def produce() -> None:
        try:
            async with asyncio.timeout(limit):
                stream = graph.astream(dict(state), stream_mode="custom")  # pyright: ignore[reportUnknownMemberType]
                async for chunk in stream:
                    queue.put_nowait(RunEvent.model_validate(chunk))
        except StepFailed:
            pass
        except TimeoutError:
            detail = f"The run took longer than {limit:g} s"
            queue.put_nowait(RunEvent(step="run", status="error", detail=detail))
        except Exception as error:
            detail = str(error) or type(error).__name__
            queue.put_nowait(RunEvent(step="run", status="error", detail=detail))
        finally:
            if cancelled is not None:
                cancelled.set()
            queue.put_nowait(None)

    task = asyncio.create_task(produce())
    try:
        while (event := await queue.get()) is not None:
            yield event
            if event.status == "error":
                return
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
