"""Deal OS backend entry point."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.api import api_router, media
from app.models.db import connect, create_tables
from app.services.indexing import sweep_interrupted


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Creates missing tables, so a fresh clone answers `[]` instead of a 500, and fails the
    creators a restart cut off mid-index, so none stays `indexing` for good."""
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

app.include_router(api_router)
app.include_router(media.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
