import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import mocks
from app.api.deps import fast_llm
from app.main import app
from app.models.db import connect, create_tables
from app.models.schemas import Organization
from app.services.llm import ModelClient
from app.services.orgs import create_org


@pytest.fixture(autouse=True)
def no_stub_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE stubs stream without pauses in tests."""
    monkeypatch.setattr(mocks, "STUB_EVENT_DELAY_S", 0)


@pytest.fixture
def conn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    """A fresh database in a temp directory, with every table created."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    connection = connect()
    create_tables(connection)
    yield connection
    connection.close()


@pytest.fixture
def org(conn: sqlite3.Connection) -> Organization:
    return create_org(conn, "Test Org")


@pytest.fixture
def client(conn: sqlite3.Connection) -> Iterator[TestClient]:
    """The app on the same temp database as `conn`."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def org_headers(org: Organization) -> dict[str, str]:
    return {"X-Org-Id": str(org.id)}


@pytest.fixture
def use_llm() -> Iterator[list[ModelClient]]:
    """Set `use_llm.append(fake)`; the route gets the last one."""
    clients: list[ModelClient] = []
    app.dependency_overrides[fast_llm] = lambda: clients[-1]
    yield clients
    app.dependency_overrides.pop(fast_llm, None)
