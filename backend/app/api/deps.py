"""Request dependencies: the database connection, the organization in `X-Org-Id` and the
LLM client."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException

from app.models.db import connect
from app.models.schemas import Organization
from app.services.llm import ModelClient, client_for
from app.services.orgs import get_org


def get_db() -> Iterator[sqlite3.Connection]:
    """One connection per request, closed afterwards."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]


def current_org(x_org_id: Annotated[int | None, Header()] = None, *, conn: Db) -> Organization:
    """The organization every scoped route works in. Missing header → 400, unknown → 404;
    a header that is not a number fails validation (422)."""
    if x_org_id is None:
        raise HTTPException(400, "X-Org-Id header is required")
    org = get_org(conn, x_org_id)
    if org is None:
        raise HTTPException(404, f"Unknown organization: {x_org_id}")
    return org


CurrentOrg = Annotated[Organization, Depends(current_org)]


def fast_llm() -> ModelClient:
    """The fast-tier client. Never raises: a missing key surfaces when it is used."""
    return client_for("fast")
