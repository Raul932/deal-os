import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.models.db import connect, create_tables


@pytest.fixture
def conn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    """A fresh database in a temp directory, with every table created."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    connection = connect()
    create_tables(connection)
    yield connection
    connection.close()
