"""Request dependencies: the database connection, the organization in `X-Org-Id` and the
LLM client."""

import sqlite3
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Header, HTTPException

from app.models.db import connect
from app.models.schemas import Organization
from app.services.cache import CacheMissError
from app.services.llm import LlmConfigError, LlmError, ModelClient, client_for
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


@contextmanager
def llm_http_errors() -> Generator[None]:
    """Turns LLM failures into HTTP errors: a demo-mode cache miss or a missing key → 503,
    any other LLM error → 502, each with a readable `detail`."""
    try:
        yield
    except CacheMissError:
        raise HTTPException(
            503, "This request is not cached in demo mode: re-warm the cache or turn DEMO_MODE off"
        ) from None
    except LlmConfigError as error:
        raise HTTPException(503, str(error)) from None
    except LlmError as error:
        raise HTTPException(502, str(error)) from None
