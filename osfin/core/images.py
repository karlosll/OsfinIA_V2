"""Compresión de imágenes a WebP y enmascarado de números de tarjeta."""
import io

from PIL import Image, ImageOps


def to_webp(data: bytes, max_side: int = 1600, quality: int = 70) -> bytes:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=quality, method=4)
    return out.getvalue()
