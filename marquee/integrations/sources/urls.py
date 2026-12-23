"""The one place a poster's address is built, for every source.

A candidate is stored as (provider, reference, metadata), never as an address. From those
three, :func:`source_url` gives the address of one of three files:

- ``working``: what a run fetches to make the 500 px file the engine reads (TMDB's
  ``w500``; fanart.tv's original; Mediux's ``jpg`` rendition, or its original when the
  rendition area is off);
- ``large``: what a large copy for the web app is made from (TMDB's original; fanart.tv's
  original; Mediux's ``jpg`` rendition for a poster at most 1000 px wide, its original for a
  wider one);
- ``original``: what a deploy writes from (each source's original).

Nothing else builds a source's address.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Literal
from urllib.parse import urlsplit

from marquee.integrations.sources.candidate import (
    PROVIDER_FANART,
    PROVIDER_MEDIUX,
    PROVIDER_TMDB,
)
from marquee.logging import PlainMessageError

TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"
FANART_ASSET_HOST = "assets.fanart.tv"
FANART_ASSET_BASE = f"https://{FANART_ASSET_HOST}"
MEDIUX_IMAGE_BASE = "https://img.mediux.io"
MEDIUX_JPG_MAX_WIDTH = 1000
"""Mediux's ``jpg`` rendition of a poster fits inside 1000x1500 (its ``GET /config``)."""
MEDIUX_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp"})

Kind = Literal["working", "large", "original"]

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_FANART_PATH = re.compile(r"^/fanart/[A-Za-z0-9._~%/-]+\.(?:jpg|jpeg|png)$", re.IGNORECASE)


class SourceAddressError(PlainMessageError, ValueError):
    """A candidate's reference or metadata cannot name a file; the detail says why."""

    def __init__(self, detail: str) -> None:
        super().__init__("Poster address not valid", detail)


def tmdb_file_name(file_path: str) -> str:
    """TMDB's file name from a path or a name, refused when it is anything else."""
    name = PurePosixPath(file_path.lstrip("/")).name
    if not name or name != file_path.lstrip("/") or name.startswith(".") or "\0" in name:
        raise SourceAddressError(f"{file_path!r} is not a TMDB file name")
    return name


def tmdb_url(file_path: str, size: str) -> str:
    """TMDB's CDN address of a poster at ``size`` (``w500``, ``original``)."""
    return f"{TMDB_IMAGE_BASE}/{size}/{tmdb_file_name(file_path)}"


def fanart_path(url: str) -> str:
    """The path of a fanart.tv poster address, checked: absolute, ``http(s)``, on fanart.tv's
    asset host, under ``/fanart/``, an image name. The address itself is never stored."""
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise SourceAddressError("fanart.tv sent an address that does not parse") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise SourceAddressError("fanart.tv sent an address that is not absolute")
    if parts.hostname.lower() != FANART_ASSET_HOST or parts.port is not None:
        raise SourceAddressError("fanart.tv sent an address off its asset host")
    if parts.query or parts.fragment or parts.username or parts.password:
        raise SourceAddressError("fanart.tv sent an address with extra parts")
    if ".." in parts.path.split("/") or not _FANART_PATH.match(parts.path):
        raise SourceAddressError("fanart.tv sent an address that is not a poster file")
    return parts.path


def mediux_id(value: str) -> str:
    if not isinstance(value, str) or not _UUID.match(value):
        raise SourceAddressError(f"{value!r} is not a Mediux asset id")
    return value


def mediux_extension(value: Any) -> str:
    extension = str(value or "").lower().lstrip(".")
    if extension not in MEDIUX_EXTENSIONS:
        raise SourceAddressError(f"{value!r} is not an image type Mediux serves")
    return extension


def _mediux_original(ref: str, meta: dict[str, Any]) -> str:
    return (
        f"{MEDIUX_IMAGE_BASE}/assets/original/{mediux_id(ref)}."
        f"{mediux_extension(meta.get('extension'))}"
    )


def _mediux_jpg(ref: str) -> str:
    return f"{MEDIUX_IMAGE_BASE}/assets/jpg/{mediux_id(ref)}.jpg"


def _width(meta: dict[str, Any]) -> int | None:
    value = meta.get("width")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def source_url(
    provider: str,
    ref: str,
    meta: dict[str, Any] | None,
    kind: Kind,
    *,
    tmdb_size: str = "w500",
) -> str:
    """The address of a candidate's ``working``, ``large``, or ``original`` file."""
    meta = meta or {}
    if provider == PROVIDER_TMDB:
        if kind == "working":
            return tmdb_url(ref, tmdb_size)
        # The original is always asked for as a JPEG.
        stem = PurePosixPath(tmdb_file_name(ref)).stem
        return f"{TMDB_IMAGE_BASE}/original/{stem}.jpg"
    if provider == PROVIDER_FANART:
        path = meta.get("path")
        if not isinstance(path, str):
            raise SourceAddressError("a fanart.tv candidate has no file path")
        return FANART_ASSET_BASE + fanart_path(FANART_ASSET_BASE + path)
    if provider == PROVIDER_MEDIUX:
        if kind == "original":
            return _mediux_original(ref, meta)
        if kind == "working":
            # The rendition was used when Mediux's ``GET /config`` said its area was on.
            return (
                _mediux_jpg(ref)
                if meta.get("working") != "original"
                else _mediux_original(ref, meta)
            )
        width = _width(meta)
        if (
            width is not None
            and width <= MEDIUX_JPG_MAX_WIDTH
            and meta.get("working") != ("original")
        ):
            return _mediux_jpg(ref)
        return _mediux_original(ref, meta)
    raise SourceAddressError(f"unknown poster source {provider!r}")


def large_from_working(provider: str, meta: dict[str, Any] | None) -> bool:
    """Whether a candidate's large copy is made from the file its run already fetched, so
    nothing is downloaded a second time (fanart.tv; Mediux at most 1000 px wide)."""
    if provider == PROVIDER_FANART:
        return True
    if provider == PROVIDER_MEDIUX:
        meta = meta or {}
        width = _width(meta)
        return meta.get("working") == "original" or (
            width is not None and width <= MEDIUX_JPG_MAX_WIDTH
        )
    return False
