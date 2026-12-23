"""Copies of a poster Marquee makes itself: the 500 px working copy and the deploy cap.

Neither fanart.tv nor Mediux sends a 500 px file, and the engine only ever reads one (its
text rules were tuned at that size). :func:`working_copy` makes it: Lanczos to 500 px wide,
written as a baseline JPEG at :data:`WORKING_JPEG_QUALITY`, the quality whose
``quality_artifacts`` and ``sharpness`` sit closest to TMDB's own ``w500`` files on designs
both sources carry (measured; the report of the poster-sources work has the numbers).

:func:`cap_width` is what a deploy writes: a JPEG at most :data:`DEPLOY_MAX_WIDTH` wide is
the original untouched; a wider one, or a PNG or WebP, is re-encoded at quality
:data:`DEPLOY_JPEG_QUALITY`.

Both are deterministic: the same bytes in give the same bytes out (no time, no random
choice, the same encoder settings every time), so a retry writes what the first attempt
would have written.
"""

from __future__ import annotations

import io
import warnings

from PIL import Image, ImageOps

from marquee.logging import PlainMessageError

WORKING_WIDTH = 500
WORKING_JPEG_QUALITY = 85
"""Measured on 2026-12-19: Mediux posters paired with the same design on TMDB by CLIP cosine
(23 pairs at 0.98 or more, 86 at 0.95). At 85 the median ``quality_artifacts`` difference
from TMDB's ``w500`` is -0.0005 on the close pairs (the smallest of 70 to 95), and the
distance over both features is the smallest there (and within 2% of 80's on the wider set).
Sharpness sits about 17% under TMDB's at every quality: the source files are softer, not the
encoding."""
DEPLOY_MAX_WIDTH = 1500
DEPLOY_JPEG_QUALITY = 95
_MAX_PIXELS = 4000 * 6000 * 2
"""Mediux allows 4000x6000; anything far past that is not a poster."""


class RenditionError(PlainMessageError, ValueError):
    """The bytes are not an image Marquee can make a copy of; the message says why."""


def _open(data: bytes) -> Image.Image:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            if image.width * image.height > _MAX_PIXELS:
                raise RenditionError(f"Image too large ({image.width} × {image.height} px)")
            image.load()
    except RenditionError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise RenditionError("Image unreadable", str(exc)) from exc
    return image


def _rgb(image: Image.Image) -> Image.Image:
    upright = ImageOps.exif_transpose(image)
    if upright.mode in {"RGBA", "LA"} or (upright.mode == "P" and "transparency" in upright.info):
        # A transparent poster is laid on black, the colour a player's screen shows around it.
        rgba = upright.convert("RGBA")
        base = Image.new("RGB", rgba.size, (0, 0, 0))
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base
    return upright.convert("RGB") if upright.mode != "RGB" else upright


def _scaled(image: Image.Image, width: int) -> Image.Image:
    if image.width <= width:
        return image
    height = max(1, round(image.height * width / image.width))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _jpeg(image: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality, optimize=False, progressive=False)
    return out.getvalue()


def image_size(data: bytes) -> tuple[int, int, str]:
    """Width, height, and Pillow's format name of an image, decoding only its header."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.width, image.height, image.format or ""
    except (OSError, ValueError, SyntaxError) as exc:
        raise RenditionError("Image unreadable", str(exc)) from exc


def working_copy(
    data: bytes, *, width: int = WORKING_WIDTH, quality: int = WORKING_JPEG_QUALITY
) -> bytes:
    """The 500 px JPEG the engine reads, made from a fetched poster. Never enlarges."""
    with _open(data) as image:
        return _jpeg(_scaled(_rgb(image), width), quality)


def cap_width(
    data: bytes, *, width: int = DEPLOY_MAX_WIDTH, quality: int = DEPLOY_JPEG_QUALITY
) -> bytes:
    """What a deploy writes from a fetched original: the original itself when it is a JPEG
    at most ``width`` wide, otherwise a JPEG of it scaled to at most ``width``."""
    with _open(data) as image:
        if image.format == "JPEG" and image.width <= width:
            return data
        return _jpeg(_scaled(_rgb(image), width), quality)
