"""Concept previews: the watermark stamped on every generated image and the brand packshot
the image model gets as its reference."""

import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.config import data_dir
from app.services.orgs import fold

WATERMARK_TEXT = "Concept preview"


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


def packshot_path(brand: str) -> Path | None:
    """`data/packshots/<slug>.png` when it exists."""
    slug = brand_slug(brand)
    if not slug:
        return None
    path = data_dir() / "packshots" / f"{slug}.png"
    return path if path.is_file() else None
