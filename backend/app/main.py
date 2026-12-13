"""Deal OS backend entry point."""

import logging
import os
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.api import api_router, media
from app.config import load_pricing
from app.models.db import connect, create_tables
from app.services.analysis_runs import sweep_interrupted_runs
from app.services.cache import demo_mode
from app.services.funnel import load_funnel
from app.services.holds import sync_all
from app.services.indexing import sweep_interrupted
from app.services.vectors import warm_embedding_model

logger = logging.getLogger(__name__)


def _console_logging() -> None:
    """The app's own loggers (`app.*`) print INFO and up to stderr: uvicorn configures only
    its own loggers, so without this an `app` INFO line (the analyzer's duration) goes nowhere."""
    app_log = logging.getLogger("app")
    if not app_log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        app_log.addHandler(handler)
        app_log.setLevel(logging.INFO)


_console_logging()


def _warm_embedding_model() -> None:
    try:
        warm_embedding_model()
    except Exception:
        logger.warning(
            "Could not warm the embedding model; the first run may be slow", exc_info=True
        )


def _warmup_allowed() -> bool:
    """No download under DEMO_MODE (no network), in CI, in a test, or with SKIP_EMBEDDING_WARMUP."""
    skip = ("CI", "PYTEST_CURRENT_TEST", "SKIP_EMBEDDING_WARMUP")
    return not demo_mode() and not any(os.environ.get(name) for name in skip)


def start_warmup() -> threading.Thread | None:
    """Warms Chroma's embedding model in a background thread, so startup never waits on the
    download. Returns the thread, or None when the warm-up is skipped."""
    if not _warmup_allowed():
        return None
    thread = threading.Thread(target=_warm_embedding_model, name="embedding-warmup", daemon=True)
    thread.start()
    return thread


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Creates missing tables, so a fresh clone answers `[]` instead of a 500, and fails the
    creators and the script analyses a restart cut off, so none stays `indexing` or
    `analyzing` for good."""
    load_pricing()  # a bad pricing.yaml (brand factors, category names) stops the start
    load_funnel()  # a bad funnel.yaml (missing key, unknown stage) stops the start
    conn = connect()
    try:
        create_tables(conn)
        sync_all(conn)  # deals Sent or Won before the Vault held slots (#136)
        sweep_interrupted(conn)
        sweep_interrupted_runs(conn)
    finally:
        conn.close()
    start_warmup()
    yield


def operation_id(route: APIRoute) -> str:
    """Operation IDs are the handler names (`get_offer`), so the generated types read well."""
    return route.name


app = FastAPI(
    title="Deal OS API",
    version="0.1.0",
    lifespan=lifespan,
    generate_unique_id_function=operation_id,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422 body, without each error's `input`: an `Infinity` or `NaN` input cannot
    be written as JSON, which turned that 422 into a 500."""
    errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


app.include_router(api_router)
app.include_router(media.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
