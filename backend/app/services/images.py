"""Concept previews: the prompt, the Gemini image call with the brand packshot as its
reference (or none, for an unbranded scene still), cached under `data/cache/images`, and the
watermark stamped on every image."""

import base64
import hashlib
import io
import os
import re
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Protocol, cast

import httpx2
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.config import data_dir, load_env
from app.models.schemas import PreviewVariant, Scene, SceneAnalysis
from app.services.cache import JsonValue, as_dict, as_list, as_str, cached
from app.services.import_files import path_under
from app.services.llm import GEMINI_URL, LlmConfigError, LlmError, load_prompt
from app.services.orgs import fold

WATERMARK_TEXT = "Concept preview"
DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-image"
MAX_SCENE_CHARS = 800
DEFAULT_CHARACTERS = "two young adults"
PLACEMENTS: dict[PreviewVariant, str] = {
    "subtle": "in the background, on a table, partly out of focus",
    "hero": "held by the main character, label readable, in focus",
}


IMAGE_ATTEMPTS = 2


def is_image(data: bytes) -> bool:
    """Whether Pillow can decode `data` as an image."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    return True


def stamp_concept_preview(png: bytes) -> bytes:
    """Stamps "Concept preview" in white on a dark band at the bottom right. PNG in, PNG out,
    same size."""
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    width, height = image.size
    font = ImageFont.load_default(size=max(12, round(height * 0.04)))
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    left, top, right, bottom = draw.textbbox((0, 0), WATERMARK_TEXT, font=font)
    pad = max(4, round(height * 0.012))
    box_w = right - left + 2 * pad
    box_h = bottom - top + 2 * pad
    margin = max(4, round(height * 0.015))
    x1, y1 = width - margin, height - margin
    x0, y0 = x1 - box_w, y1 - box_h
    draw.rectangle((x0, y0, x1, y1), fill=(0, 0, 0, 153))
    draw.text((x0 + pad - left, y0 + pad - top), WATERMARK_TEXT, font=font, fill="white")
    stamped = Image.alpha_composite(image, overlay).convert("RGB")
    out = io.BytesIO()
    stamped.save(out, format="PNG")
    return out.getvalue()


def brand_slug(brand: str) -> str:
    """A file-safe slug of a brand name: folded, `[a-z0-9-]` only."""
    return re.sub(r"[\W_]+", "-", fold(brand), flags=re.ASCII).strip("-")


def _packshot_folder(org_id: int) -> Path | None:
    return path_under(data_dir() / "packshots", str(org_id), "")


def packshot_path(org_id: int, brand: str) -> Path | None:
    """The brand's product image: the organization's own `data/packshots/<org_id>/<slug>.png`
    first, then the shared seed image `data/packshots/<slug>.png` (read-only). `None` when
    neither exists."""
    slug = brand_slug(brand)
    if not slug:
        return None
    folder = _packshot_folder(org_id)
    own = path_under(folder, slug, ".png") if folder is not None else None
    if own is not None and own.is_file():
        return own
    shared = path_under(data_dir() / "packshots", slug, ".png")
    return shared if shared is not None and shared.is_file() else None


MAX_PACKSHOT_BYTES = 5 * 1024 * 1024
MAX_PACKSHOT_PIXELS = 40_000_000
REPLACE_ATTEMPTS = 10
PACKSHOT_FORMATS = ["PNG", "JPEG"]
PACKSHOT_CONTENT_TYPES = {"image/png", "image/jpeg"}


def _replace(source: str, target: Path) -> None:
    """`os.replace`, retried a few times: on Windows it fails with PermissionError while another
    upload is replacing the same file."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(0.02 * (attempt + 1))


def save_packshot(org_id: int, brand: str, data: bytes) -> Path:
    """Saves `data` as the organization's product image for the brand,
    `data/packshots/<org_id>/<slug>.png`, converted to PNG (EXIF orientation applied) and
    replacing that organization's earlier one. The shared seed folder is never written.
    `ValueError` for a brand with no letter or digit, for bytes that are not a PNG or JPEG, or
    for an image over 40 megapixels; nothing is written then. The size limit is the caller's."""
    slug = brand_slug(brand)
    if not slug:
        raise ValueError("Send a brand name with a letter or a digit")
    try:
        with Image.open(io.BytesIO(data), formats=PACKSHOT_FORMATS) as image:
            width, height = image.size
            if width * height > MAX_PACKSHOT_PIXELS:
                raise ValueError("The image is too large: at most 40 megapixels")
            image.load()
            converted = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("The file is not a PNG or JPEG image") from None
    out = io.BytesIO()
    converted.save(out, format="PNG")
    folder = data_dir() / "packshots" / str(org_id)  # an int: a safe single name
    folder.mkdir(parents=True, exist_ok=True)
    path = path_under(folder, slug, ".png")
    if path is None:
        raise ValueError("Send a brand name with a letter or a digit")
    # A temp file of its own per upload, so two uploads for one brand never share one.
    descriptor, partial = tempfile.mkstemp(dir=folder, prefix=".upload-", suffix=".part")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(out.getvalue())
        _replace(partial, path)  # a reader never sees a half-written image
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise
    return path


class ImageRejectedError(LlmError):
    """The image model answered (and was paid) but the answer is unusable: no image, a blocked
    or empty answer, bad data. Retrying costs money again, so the Vault never does it alone."""


class ImageClient(Protocol):
    @property
    def model_id(self) -> str: ...

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes: ...


class GeminiImageClient:
    """Gemini `generateContent` over REST: a text prompt plus an optional reference PNG in, a
    PNG out."""

    def __init__(
        self, model_id: str, api_key: str | None, http: httpx2.Client | None = None
    ) -> None:
        self._model = model_id
        self._key = api_key
        self._http = http or httpx2.Client(timeout=60)

    @property
    def model_id(self) -> str:
        return self._model

    def generate_image(self, prompt: str, reference_png: bytes | None) -> bytes:
        if not self._key:
            raise LlmConfigError("GEMINI_API_KEY is not set")
        parts: list[JsonValue] = [{"text": prompt}]
        if reference_png is not None:
            reference = base64.b64encode(reference_png).decode("ascii")
            parts.append({"inlineData": {"mimeType": "image/png", "data": reference}})
        body: dict[str, JsonValue] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"]},
        }
        try:
            response = self._http.post(
                f"{GEMINI_URL}/models/{self._model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self._key},
            )
        except httpx2.HTTPError as error:
            raise LlmError(f"Gemini image request failed: {type(error).__name__}") from None
        if response.status_code == 429:
            raise LlmError("Gemini image: rate limit, try again in a minute")
        if response.status_code >= 300:
            raise LlmError(f"Gemini image: returned {response.status_code}")
        try:
            data = cast(JsonValue, response.json())
        except ValueError:
            raise ImageRejectedError("Gemini image: the body is not JSON") from None
        candidates = as_list(as_dict(data).get("candidates"))
        parts = (
            as_list(as_dict(as_dict(candidates[0]).get("content")).get("parts"))
            if candidates
            else []
        )
        for part in parts:
            if as_dict(part).get("thought") is True:  # a draft image: the final one follows
                continue
            encoded = as_str(as_dict(as_dict(part).get("inlineData")).get("data"))
            if encoded:
                try:
                    return base64.b64decode(encoded, validate=True)
                except ValueError:
                    raise ImageRejectedError("Gemini image: the image data is not base64") from None
        raise ImageRejectedError("Gemini image: no image in the answer (blocked or empty)")


@lru_cache(maxsize=1)
def _shared_http() -> httpx2.Client:
    return httpx2.Client(timeout=60)


def image_client() -> ImageClient:
    """The image client. A missing key surfaces at `generate_image`, not here."""
    load_env()
    model = os.environ.get("GEMINI_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL
    return GeminiImageClient(model, os.environ.get("GEMINI_API_KEY") or None, _shared_http())


def _cut(text: str, limit: int) -> str:
    """`text` on one line, cut at a word boundary to at most `limit` characters."""
    flat = " ".join(text.split()).rstrip(" .")
    if len(flat) <= limit:
        return flat
    head = flat[: limit + 1]
    space = head.rfind(" ")
    return (head[:space] if space > 0 else flat[:limit]).rstrip(" .,;:")


def preview_prompt(
    scene: Scene | SceneAnalysis, characters: list[str], variant: PreviewVariant
) -> str:
    """The image prompt for a product placed in `scene`, subtle or hero."""
    names = [c for c in dict.fromkeys(c.strip() for c in characters) if c]
    return load_prompt(
        "placement_preview",
        scene_heading=scene.heading,
        scene_description=_cut(scene.text, MAX_SCENE_CHARS),
        characters=", ".join(names) or DEFAULT_CHARACTERS,
        placement=PLACEMENTS[variant],
    )


def still_prompt(
    scene: Scene | SceneAnalysis, characters: list[str], category: str, variant: PreviewVariant
) -> str:
    """The image prompt for an unbranded product of `category` in `scene`: the scene still a
    card shows when no brand has a product image."""
    names = [c for c in dict.fromkeys(c.strip() for c in characters) if c]
    return load_prompt(
        "scene_still",
        scene_heading=scene.heading,
        scene_description=_cut(scene.text, MAX_SCENE_CHARS),
        characters=", ".join(names) or DEFAULT_CHARACTERS,
        product=category.replace("_", " "),
        placement=PLACEMENTS[variant],
    )


def generate_image_cached(prompt: str, packshot: bytes | None, client: ImageClient) -> bytes:
    """The raw (unstamped) image for `prompt` and `packshot` (None: no reference image),
    cached as base64."""
    request: dict[str, JsonValue] = {
        "model": client.model_id,
        "prompt": prompt,
        "packshot_sha256": hashlib.sha256(packshot).hexdigest() if packshot is not None else None,
    }

    def fetch() -> JsonValue:
        # Only bytes that decode as an image are cached; a bad answer gets one retry.
        for _ in range(IMAGE_ATTEMPTS):
            data = client.generate_image(prompt, packshot)
            if is_image(data):
                return base64.b64encode(data).decode("ascii")
        raise ImageRejectedError("Gemini image: the answer is not a valid image")

    encoded = as_str(cached("images", request, fetch))
    if encoded is None:
        raise LlmError("Gemini image: the cached answer is empty")
    return base64.b64decode(encoded)
