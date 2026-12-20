"""The Mediux client: a movie's posters, the download of one, and the service's own check.

Reading needs no account and no key. Mediux's published rules for integrations are
followed here and where its posters are shown: every request names Marquee in its
``User-Agent``; nothing is polled (a run asks for one movie's assets once: the lookup by
TMDB id, which redirects to Mediux's own movie, then that movie's assets; the health check
asks ``GET /config`` and nothing per title); a 429 waits as asked; ids are stored, never
addresses; the creator's name travels with every poster, to be shown wherever it is.

Routes (checked against the live service on 2026-12-19):

- ``GET /movies/tmdb/{tmdb id}``: 302 to ``/movies/{id}``, 404 when Mediux does not know
  the movie (``/movies/tmdb/{id}/assets`` answers 400, so the lookup comes first);
- ``GET /movies/{id}/assets``: ``data.posters[]``, every poster of the movie, newest
  first: ``id`` (uuid), ``extension``, ``language`` (``xx`` textless), ``edition``,
  ``width``, ``height``, ``fileSize``, ``set`` (``kind``, ``id``), ``creator`` (``id``,
  ``username``), ``createdAt``, ``updatedAt``;
- ``GET /config``: ``data.images.areas.assets.jpg`` says whether the ``jpg`` rendition (a
  JPEG inside 1000x1500) is served. When it is, a run fetches that rendition and makes its
  own 500 px copy; when it is not, the original.

Only English (``en``), textless (``xx``), and posters with no language are kept.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from marquee.integrations.sources.base import SourceFailedError
from marquee.integrations.sources.candidate import ENGLISH, PROVIDER_MEDIUX, PosterCandidate
from marquee.integrations.sources.http import get, get_image
from marquee.integrations.sources.urls import (
    SourceAddressError,
    mediux_extension,
    mediux_id,
    source_url,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://api.mediux.io"
TEXTLESS = "xx"
TIMEOUT_S = 30.0
CONFIG_TTL_S = 3600.0
"""How long one ``GET /config`` answer is used before it is asked again (per process)."""
_MOVIE_PATH = re.compile(r"^/movies/(\d{1,12})/?$")


@dataclass(frozen=True)
class MediuxConfig:
    """What Marquee reads from ``GET /config``."""

    jpg: bool
    """Whether the ``jpg`` rendition of an asset is served."""


_config_cache: tuple[float, MediuxConfig] | None = None


def parse_config(data: Any) -> MediuxConfig:
    try:
        areas = data["data"]["images"]["areas"]
        jpg = areas["assets"]["jpg"]
    except (KeyError, TypeError) as exc:
        raise SourceFailedError("Mediux's configuration does not describe its images") from exc
    return MediuxConfig(jpg=jpg is True)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _text(value: Any, limit: int = 80) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def parse_posters(data: Any, *, jpg: bool) -> list[PosterCandidate]:
    """The English, textless, and language-free posters of an assets answer, in Mediux's
    order (newest first). A malformed entry is left out; an answer that is not an assets
    object raises :class:`SourceFailedError`."""
    try:
        entries = data["data"]["posters"]
    except (KeyError, TypeError) as exc:
        raise SourceFailedError("Mediux sent an answer without posters") from exc
    if not isinstance(entries, list):
        raise SourceFailedError("Mediux sent posters that are not a list")
    posters: list[PosterCandidate] = []
    left_out = 0
    for entry in entries:
        if not isinstance(entry, dict):
            left_out += 1
            continue
        language = entry.get("language")
        language = language.strip().lower() if isinstance(language, str) else None
        if language not in (ENGLISH, TEXTLESS, None, ""):
            continue
        try:
            asset_id = mediux_id(str(entry.get("id") or ""))
            extension = mediux_extension(entry.get("extension"))
        except SourceAddressError:
            left_out += 1
            continue
        width, height = _int(entry.get("width")), _int(entry.get("height"))
        if width is None or height is None:
            left_out += 1
            continue
        creator = entry.get("creator") if isinstance(entry.get("creator"), dict) else {}
        poster_set = entry.get("set") if isinstance(entry.get("set"), dict) else {}
        meta: dict[str, Any] = {
            "extension": extension,
            "language": language or None,
            "edition": _text(entry.get("edition")),
            "width": width,
            "height": height,
            "file_size": _int(entry.get("fileSize")),
            "set_kind": _text(poster_set.get("kind")),
            "set_id": _int(poster_set.get("id")),
            "creator_id": _text(creator.get("id")),
            "creator_username": _text(creator.get("username")),
            "created_at": _text(entry.get("createdAt"), 40),
            "working": "jpg" if jpg else "original",
        }
        posters.append(
            PosterCandidate(
                file_path=f"/mediux-{asset_id}.jpg",
                width=width,
                height=height,
                aspect_ratio=width / height,
                language=ENGLISH if language == ENGLISH else None,
                # Mediux has no votes: the engine gives the neutral prior.
                vote_average=0.0,
                vote_count=0,
                provider=PROVIDER_MEDIUX,
                provider_ref=asset_id,
                provider_meta=meta,
            )
        )
    if left_out:
        logger.warning("MEDIUX | %d poster entr(y/ies) left out as malformed", left_out)
    return posters


class MediuxClient:
    """One run's (or one check's) Mediux client."""

    name = PROVIDER_MEDIUX

    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        timeout: float = TIMEOUT_S,
        transport: httpx.AsyncBaseTransport | None = None,
        retries: int = 2,
        use_cached_config: bool = True,
    ) -> None:
        self._base_url = base_url
        self._retries = retries
        self._use_cached_config = use_cached_config
        self._client = httpx.AsyncClient(
            timeout=timeout, transport=transport, follow_redirects=False
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _json(self, path: str) -> Any:
        response = await get(
            self._client,
            f"{self._base_url}{path}",
            retries=self._retries,
            headers={"Accept": "application/json"},
        )
        if response.status_code != 200:
            raise SourceFailedError(f"Mediux answered HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise SourceFailedError("Mediux sent an answer that is not JSON") from exc

    async def config(self) -> MediuxConfig:
        """``GET /config``, kept for :data:`CONFIG_TTL_S` in this process."""
        global _config_cache
        now = time.monotonic()
        if self._use_cached_config and _config_cache and now - _config_cache[0] < CONFIG_TTL_S:
            return _config_cache[1]
        found = parse_config(await self._json("/config"))
        _config_cache = (now, found)
        return found

    async def movie_id(self, tmdb_id: int) -> int | None:
        """Mediux's id of the movie with this TMDB id, or None when it does not know it."""
        response = await get(
            self._client,
            f"{self._base_url}/movies/tmdb/{int(tmdb_id)}",
            retries=self._retries,
            headers={"Accept": "application/json"},
        )
        if response.status_code == 404:
            return None
        if response.status_code in (301, 302, 303, 307, 308):
            location = httpx.URL(response.headers.get("location", ""))
            match = _MOVIE_PATH.match(location.path)
            if match is None or (location.host and location.host != httpx.URL(self._base_url).host):
                raise SourceFailedError("Mediux redirected the lookup somewhere unexpected")
            return int(match.group(1))
        if response.status_code == 200:
            try:
                value = response.json()["data"]["id"]
                return int(value)
            except (ValueError, KeyError, TypeError) as exc:
                raise SourceFailedError("Mediux sent a movie without an id") from exc
        raise SourceFailedError(f"Mediux answered HTTP {response.status_code}")

    async def list_posters(self, tmdb_id: int) -> list[PosterCandidate]:
        found = await self.movie_id(tmdb_id)
        if found is None:
            return []
        config = await self.config()
        return parse_posters(await self._json(f"/movies/{found}/assets"), jpg=config.jpg)

    async def download(self, candidate: PosterCandidate) -> httpx.Response:
        url = source_url(PROVIDER_MEDIUX, candidate.ref, candidate.provider_meta, "working")
        return await get_image(self._client, url, retries=self._retries)
