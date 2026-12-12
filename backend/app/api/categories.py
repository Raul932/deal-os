"""The shared sponsor categories, for the brief form's Category select (#127)."""

from fastapi import APIRouter

from app.config import load_categories

router = APIRouter(tags=["categories"])


@router.get("/categories", response_model=list[str])
def list_categories() -> list[str]:
    """The names of `categories.yaml`, in file order."""
    return list(load_categories())
