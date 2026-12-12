"""The organization's own assets in the Vault (#138): events it runs and catalog tracks."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.deps import CurrentOrg, Db, fast_llm, llm_http_errors, track_deps
from app.models.schemas import OwnAsset, OwnAssetCreate, OwnAssetUpdate, TrackCandidate
from app.services import own_assets, track_themes, vault_overview
from app.services.llm import ModelClient
from app.services.transcripts import TranscriptSources

router = APIRouter(tags=["vault"])


def _found(conn: Db, org_id: int, asset_id: int) -> OwnAsset:
    asset = vault_overview.own_asset(conn, org_id, asset_id)
    if asset is None:
        raise HTTPException(404, f"Unknown asset: {asset_id}")
    return asset


@router.get("/own-assets/track-candidates", response_model=list[TrackCandidate])
def track_candidates(org: CurrentOrg, conn: Db, q: str = "") -> list[TrackCandidate]:
    """YouTube videos of the organization's label artists, most viewed first, whose title
    holds `q` (case and diacritics ignored). Videos that are already tracks are left out."""
    return own_assets.track_candidates(conn, org.id, q)


@router.post("/own-assets", status_code=201, response_model=OwnAsset)
def create_asset(body: OwnAssetCreate, org: CurrentOrg, conn: Db) -> OwnAsset:
    """Adds an event or a catalog track. Errors: 422 for a blank name, a price that is not
    above 0 or a video that is not a YouTube video of the organization's creators; 409 for a
    video that is already a track."""
    try:
        row = own_assets.create_asset(conn, org.id, body, datetime.now(UTC))
    except own_assets.AssetInvalid as error:
        raise HTTPException(422, str(error)) from None
    except own_assets.AssetConflict as error:
        raise HTTPException(409, str(error)) from None
    return _found(conn, org.id, row.id)


@router.patch("/own-assets/{asset_id}", response_model=OwnAsset)
def update_asset(asset_id: int, body: OwnAssetUpdate, org: CurrentOrg, conn: Db) -> OwnAsset:
    """Changes the fields sent. Errors: 422 for a blank name, a price that is not above 0,
    partners on a track, categories on an event or an unknown category; 404 for another
    organization's asset."""
    try:
        row = own_assets.update_asset(conn, org.id, asset_id, body)
    except own_assets.AssetInvalid as error:
        raise HTTPException(422, str(error)) from None
    if row is None:
        raise HTTPException(404, f"Unknown asset: {asset_id}")
    return _found(conn, org.id, asset_id)


@router.delete("/own-assets/{asset_id}", status_code=204)
def delete_asset(asset_id: int, org: CurrentOrg, conn: Db) -> Response:
    """Deletes the asset. Saved deals that include it keep it. 404 for another organization's
    asset."""
    if not own_assets.delete_asset(conn, org.id, asset_id):
        raise HTTPException(404, f"Unknown asset: {asset_id}")
    return Response(status_code=204)


@router.post("/own-assets/{asset_id}/read", response_model=OwnAsset)
def read_track(
    asset_id: int,
    org: CurrentOrg,
    conn: Db,
    llm: Annotated[ModelClient, Depends(fast_llm)],
    sources: Annotated[TranscriptSources, Depends(track_deps)],
) -> OwnAsset:
    """Reads a catalog track (#141): its lyrics from the video's captions (Whisper when there
    are none and a Groq key is set), then one model call for a one-sentence theme and up to
    five sponsor categories with their reasons. Replaces categories set by hand. Errors: 422
    for an event, 404 for another organization's asset, 502 when the model fails (the asset is
    left as it was), 503 without a key or on a demo-mode cache miss."""
    try:
        with llm_http_errors():
            row = track_themes.read_track(conn, org.id, asset_id, client=llm, sources=sources)
    except own_assets.AssetInvalid as error:
        raise HTTPException(422, str(error)) from None
    if row is None:
        raise HTTPException(404, f"Unknown asset: {asset_id}")
    return _found(conn, org.id, asset_id)
