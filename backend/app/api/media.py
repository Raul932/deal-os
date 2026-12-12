"""Evidence images under `data/media` (TikTok covers, imported screenshots). Not part of the
API contract."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import data_dir

router = APIRouter()


@router.get("/media/{path:path}", include_in_schema=False)
def get_media(path: str) -> FileResponse:
    root = (data_dir() / "media").resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(target)
