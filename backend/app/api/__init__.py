"""All API routes under `/api`. Routes in `scoped` need the `X-Org-Id` header."""

from fastapi import APIRouter, Depends

from app.api import orgs
from app.api.deps import current_org

scoped = APIRouter(dependencies=[Depends(current_org)])

api_router = APIRouter(prefix="/api")
api_router.include_router(orgs.router)
api_router.include_router(scoped)
