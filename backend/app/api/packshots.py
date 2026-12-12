"""Product images (packshots): the reference picture a concept preview is made from, one PNG
per brand and organization under `data/packshots/<org_id>/`. The shared seed folder
`data/packshots/` is read-only."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.routing import APIRoute

from app.api.deps import CurrentOrg
from app.models.schemas import PackshotCheck
from app.services import images

TOO_BIG = "The image is over 5 MB"
FORM_OVERHEAD = 64 * 1024  # the multipart framing and the brand field around the file


class BoundedBodyRoute(APIRoute):
    """Refuses a body over the file limit (plus form overhead) before it is read: by its
    `Content-Length` up front, and for a chunked body at the chunk that crosses the limit."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        limit = images.MAX_PACKSHOT_BYTES + FORM_OVERHEAD

        async def bounded(request: Request) -> Response:
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                raise HTTPException(413, TOO_BIG)
            received = 0
            receive = request.receive

            async def counting() -> Any:
                nonlocal received
                message = await receive()
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > limit:
                        raise HTTPException(413, TOO_BIG)
                return message

            return await handler(Request(request.scope, counting))

        return bounded


router = APIRouter(tags=["packshots"], route_class=BoundedBodyRoute)


@router.post("/packshots", status_code=201, response_model=PackshotCheck)
def upload_packshot(
    org: CurrentOrg,
    brand: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
) -> PackshotCheck:
    """Multipart: the brand's product image (PNG or JPEG), saved for this organization as
    `data/packshots/<org_id>/<slug>.png` and replacing its earlier one; other organizations
    and the shared seed images are untouched. Errors: 413 over 5 MB, 422 for a file that is
    not a PNG or JPEG, an image over 40 megapixels or a brand with no letter or digit;
    nothing is written then."""
    if file.content_type and file.content_type not in {
        *images.PACKSHOT_CONTENT_TYPES,
        "application/octet-stream",
    }:
        raise HTTPException(422, "The file is not a PNG or JPEG image")
    data = file.file.read(images.MAX_PACKSHOT_BYTES + 1)
    if len(data) > images.MAX_PACKSHOT_BYTES:
        raise HTTPException(413, TOO_BIG)
    try:
        images.save_packshot(org.id, brand, data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return PackshotCheck(brand=brand.strip(), has_image=True)


@router.get("/packshots/check", response_model=list[PackshotCheck])
def check_packshots(org: CurrentOrg, brand: Annotated[list[str], Query()]) -> list[PackshotCheck]:
    """Whether each brand asked has a product image for this organization (its own, or a
    shared seed image), one answer per `brand`, in order."""
    return [
        PackshotCheck(brand=b, has_image=images.packshot_path(org.id, b) is not None) for b in brand
    ]
