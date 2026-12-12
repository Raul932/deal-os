import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import deps, mocks
from app.api.deps import fast_llm, index_deps
from app.main import app
from app.models.db import connect, create_tables
from app.models.schemas import Organization
from app.services import llm
from app.services.cache import JsonValue
from app.services.indexing import IndexDeps
from app.services.llm import ModelClient, VisionClient
from app.services.orgs import create_org


@pytest.fixture(autouse=True)
def no_stub_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE stubs stream without pauses in tests."""
    monkeypatch.setattr(mocks, "STUB_EVENT_DELAY_S", 0)


class NoLlm:
    """Stands in for the real client: a test that reaches the LLM without a fake fails."""

    @property
    def model_id(self) -> str:
        return "no-llm"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise AssertionError("a test reached the real LLM: inject a fake client")

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        raise AssertionError("a test reached the real LLM: inject a fake client")


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    def client_for(tier: llm.Tier) -> ModelClient:
        return NoLlm()

    def vision_client_for(tier: llm.Tier) -> VisionClient:
        return NoLlm()

    monkeypatch.setattr(llm, "client_for", client_for)
    monkeypatch.setattr(llm, "vision_client_for", vision_client_for)
    monkeypatch.setattr(deps, "client_for", client_for)


@pytest.fixture(autouse=True)
def no_real_index_clients() -> Iterator[None]:
    """Routes that index creators get no YouTube client and no Apify token unless a test
    overrides `index_deps` with fakes: no test reaches the real services."""
    app.dependency_overrides[index_deps] = lambda: IndexDeps(None, None)
    yield
    app.dependency_overrides.pop(index_deps, None)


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
