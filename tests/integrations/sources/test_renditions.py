from __future__ import annotations

import io

import pytest
from PIL import Image

from marquee.integrations.sources.renditions import (
    WORKING_JPEG_QUALITY,
    RenditionError,
    cap_width,
    image_size,
    working_copy,
)
from marquee.logging import with_detail


def _image(width: int, height: int, fmt: str = "JPEG", mode: str = "RGB") -> bytes:
    image = Image.new(mode, (width, height))
    for x in range(0, width, 7):
        for y in range(0, height, 11):
            image.putpixel((x, y), (x % 256, y % 256, 90, 128)[: len(mode)])
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


def test_the_working_copy_is_a_500_px_jpeg_and_the_same_bytes_every_time() -> None:
    original = _image(1000, 1426)
    first = working_copy(original)
    assert first == working_copy(original)
    assert image_size(first) == (500, 713, "JPEG")


def test_the_working_copy_never_enlarges() -> None:
    assert image_size(working_copy(_image(400, 600)))[:2] == (400, 600)


def test_a_transparent_png_becomes_an_rgb_jpeg() -> None:
    copy = working_copy(_image(1000, 1500, "PNG", "RGBA"))
    with Image.open(io.BytesIO(copy)) as image:
        assert (image.format, image.mode, image.width) == ("JPEG", "RGB", 500)


def test_the_quality_is_a_fixed_measured_value() -> None:
    assert 50 <= WORKING_JPEG_QUALITY <= 100


def test_a_jpeg_at_most_1500_wide_is_deployed_untouched() -> None:
    fanart = _image(1000, 1426)
    assert cap_width(fanart) is fanart
    exact = _image(1500, 2250)
    assert cap_width(exact) is exact


def test_a_wider_jpeg_is_scaled_to_1500_deterministically() -> None:
    wide = _image(2000, 3000)
    capped = cap_width(wide)
    assert capped == cap_width(wide)
    assert image_size(capped) == (1500, 2250, "JPEG")


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_a_png_or_webp_is_converted_to_jpeg_even_when_narrow(fmt: str) -> None:
    capped = cap_width(_image(1000, 1500, fmt))
    assert image_size(capped) == (1000, 1500, "JPEG")


def test_bytes_that_are_not_an_image_are_refused() -> None:
    for refuse in (lambda: working_copy(b"<html>nope</html>"), lambda: cap_width(b"")):
        with pytest.raises(RenditionError) as refused:
            refuse()
        assert str(refused.value) == "Image unreadable"
        assert "cannot identify image file" in with_detail(refused.value)
