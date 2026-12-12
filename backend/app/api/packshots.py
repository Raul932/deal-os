"""Product images (packshots): the reference picture a concept preview is made from, one PNG
per brand under `data/packshots/`, shared by every organization."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.models.schemas import PackshotCheck
from app.services import images

router = APIRouter(tags=["packshots"])


@router.post("/packshots", status_code=201, response_model=PackshotCheck)
def upload_packshot(
    brand: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> PackshotCheck:
    """Multipart: the brand's product image (PNG or JPEG), saved as `data/packshots/<slug>.png`
    and replacing an earlier one. Errors: 413 over 5 MB, 422 for a file that is not an image or
    a brand with no letter or digit; nothing is written then."""
    data = file.file.read(images.MAX_PACKSHOT_BYTES + 1)
    if len(data) > images.MAX_PACKSHOT_BYTES:
        raise HTTPException(413, "The image is over 5 MB")
    try:
        images.save_packshot(brand, data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return PackshotCheck(brand=brand.strip(), has_image=True)


@router.get("/packshots/check", response_model=list[PackshotCheck])
def check_packshots(brand: Annotated[list[str], Query()]) -> list[PackshotCheck]:
    """Whether each brand asked has a product image, one answer per `brand`, in order."""
    return [PackshotCheck(brand=b, has_image=images.packshot_path(b) is not None) for b in brand]
