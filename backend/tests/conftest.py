import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.models.db import connect, create_tables
from app.models.schemas import Organization
from app.services.orgs import create_org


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
