"""All API routes under `/api`. Routes in `scoped` need the `X-Org-Id` header.

`include_router` copies routes, so every router goes into `scoped` before `scoped` goes into
`api_router`.
"""

from fastapi import APIRouter, Depends

from app.api import (
    analyze_url,
    brand_contacts,
    brand_outreach,
    briefs,
    categories,
    connect,
    creators,
    entities,
    offers,
    orgs,
    own_assets,
    packshots,
    pitches,
    pricing_rules,
    productions,
    proof,
    radar,
    share,
    slots,
    sponsors,
    vault,
    watchlist,
)
from app.api.deps import current_org

scoped = APIRouter(dependencies=[Depends(current_org)])
for module in (
    entities,
    sponsors,
    pricing_rules,
    categories,
    creators,
    analyze_url,
    briefs,
    offers,
    productions,
    slots,
    packshots,
    vault,
    own_assets,
    radar,
    pitches,
    proof,
    watchlist,
    brand_contacts,
    brand_outreach,
):
    scoped.include_router(module.router)

api_router = APIRouter(prefix="/api")
api_router.include_router(orgs.router)
api_router.include_router(connect.router)
api_router.include_router(share.router)  # the share token is the key: no organization header
api_router.include_router(scoped)
