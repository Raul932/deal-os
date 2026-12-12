"""Stub responses: every body comes from a fixture in contracts/mocks/, validated by its model.

Later issues replace one handler at a time with real code; the shapes stay the same.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel, TypeAdapter

from app.config import MOCKS_DIR

M = TypeVar("M", bound=BaseModel)

STUB_EVENT_DELAY_S: float = 0.25


def _read(name: str) -> bytes:
    return (MOCKS_DIR / f"{name}.json").read_bytes()


def mock(name: str, model: type[M]) -> M:
    """The fixture `contracts/mocks/<name>.json` as one `model`."""
    return model.model_validate_json(_read(name))


def mock_list(name: str, model: type[M]) -> list[M]:
    """The fixture `contracts/mocks/<name>.json` as a list of `model`."""
    adapter: TypeAdapter[list[M]] = TypeAdapter(list[model])  # pyright: ignore[reportInvalidTypeForm]
    return adapter.validate_json(_read(name))


async def mock_events(name: str, model: type[M]) -> AsyncIterator[M]:
    """Each event of a list fixture, `STUB_EVENT_DELAY_S` apart (read on every call)."""
    for index, event in enumerate(mock_list(name, model)):
        if index:
            await asyncio.sleep(STUB_EVENT_DELAY_S)
        yield event
