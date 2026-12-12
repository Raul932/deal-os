"""Deal OS backend entry point."""

import logging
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
from app.services.indexing import sweep_interrupted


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


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Creates missing tables, so a fresh clone answers `[]` instead of a 500, and fails the
    creators a restart cut off mid-index, so none stays `indexing` for good."""
    load_pricing()  # a bad pricing.yaml (brand factors, category names) stops the start
    conn = connect()
    try:
        create_tables(conn)
        sweep_interrupted(conn)
    finally:
        conn.close()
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
