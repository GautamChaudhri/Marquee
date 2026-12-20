"""The fanart.tv client: a movie's posters, and the download of one.

``GET https://webservice.fanart.tv/v3.2/movies/{tmdb id}`` with the project key
(``api-key`` header, required) and the owner's personal key (``client-key`` header,
optional). The keys travel as headers, never in the address, so no address an error or a
log carries holds them. A movie it has no art for answers 404: that is no posters, not a
failure. Posters (``movieposter``) are JPEGs of 1000x1426; each entry's fields are strings:
``id``, ``url``, ``lang``, ``likes``, ``width``, ``height`` (and ``added`` on some). Only
English (``en``) and textless (``00``) posters are kept, as TMDB's ``en,null``.

The address an entry gives is checked (absolute, on fanart.tv's asset host, a poster file;
:func:`marquee.integrations.sources.urls.fanart_path`) and only its path is kept. fanart.tv
sends no smaller rendition worth fetching, so the run fetches the original and makes its
own 500 px copy. A 429 waits as ``Retry-After`` says.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from marquee.integrations.sources.base import SourceFailedError
from marquee.integrations.sources.candidate import ENGLISH, PROVIDER_FANART, PosterCandidate
from marquee.integrations.sources.http import get, get_image
from marquee.integrations.sources.urls import SourceAddressError, fanart_path, source_url

logger = logging.getLogger(__name__)

BASE_URL = "https://webservice.fanart.tv/v3.2"
TEXTLESS = "00"
LANGUAGES = (ENGLISH, TEXTLESS)
DEFAULT_SIZE = (1000, 1426)
"""fanart.tv's upload rule for a movie poster; an entry without a size is taken as this."""
TIMEOUT_S = 30.0
_ID = re.compile(r"^[0-9A-Za-z]{1,40}$")


class FanartKeyError(SourceFailedError):
    """fanart.tv refused the key."""


def _int(value: Any, default: int) -> int:
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def parse_posters(data: Any) -> list[PosterCandidate]:
    """The English and textless posters of a ``/movies/{id}`` answer, most liked first.

    An entry that is malformed, or whose address is not a fanart.tv poster file, is left
    out; an answer that is not an object raises :class:`SourceFailedError`.
    """
    if not isinstance(data, dict):
        raise SourceFailedError("fanart.tv sent an answer that is not a movie")
    entries = data.get("movieposter") or []
    if not isinstance(entries, list):
        raise SourceFailedError("fanart.tv sent posters that are not a list")
    posters: list[PosterCandidate] = []
    left_out = 0
    for entry in entries:
        if not isinstance(entry, dict):
            left_out += 1
            continue
        lang = str(entry.get("lang") or "").strip().lower()
        if lang not in LANGUAGES:
            continue
        image_id = str(entry.get("id") or "")
        try:
            if not _ID.match(image_id):
                raise SourceAddressError("no usable id")
            path = fanart_path(str(entry.get("url") or ""))
        except SourceAddressError:
            left_out += 1
            continue
        width = _int(entry.get("width"), DEFAULT_SIZE[0])
        height = _int(entry.get("height"), DEFAULT_SIZE[1])
        likes = _int(entry.get("likes"), 0)
        meta: dict[str, Any] = {
            "path": path,
            "lang": lang,
            "likes": likes,
            "width": width,
            "height": height,
        }
        if isinstance(entry.get("added"), str):
            meta["added"] = entry["added"][:40]
        posters.append(
            PosterCandidate(
                file_path=f"/fanart-{image_id}.jpg",
                width=width,
                height=height,
                aspect_ratio=width / height,
                language=ENGLISH if lang == ENGLISH else None,
                # No votes: the engine gives such a poster the neutral prior TMDB posters
                # without votes get. Likes are kept in the metadata only.
                vote_average=0.0,
                vote_count=0,
                provider=PROVIDER_FANART,
                provider_ref=image_id,
                provider_meta=meta,
            )
        )
    if left_out:
        logger.warning("FANART | %d poster entr(y/ies) left out as malformed", left_out)
    posters.sort(key=lambda p: (-int(p.provider_meta["likes"]), p.file_path))
    return posters


class FanartClient:
    """One run's (or one test's) fanart.tv client. The keys never reach a log."""

    name = PROVIDER_FANART

    def __init__(
        self,
        project_key: str,
        personal_key: str | None = None,
        *,
        base_url: str = BASE_URL,
        timeout: float = TIMEOUT_S,
        transport: httpx.AsyncBaseTransport | None = None,
        retries: int = 2,
    ) -> None:
        self._key_headers = {"api-key": project_key}
        if personal_key:
            self._key_headers["client-key"] = personal_key
        self._base_url = base_url
        self._retries = retries
        self._client = httpx.AsyncClient(
            timeout=timeout, transport=transport, follow_redirects=False
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def list_posters(self, tmdb_id: int) -> list[PosterCandidate]:
        response = await get(
            self._client,
            f"{self._base_url}/movies/{int(tmdb_id)}",
            retries=self._retries,
            headers={"Accept": "application/json", **self._key_headers},
        )
        if response.status_code == 404:
            return []
        if response.status_code in (401, 403):
            raise FanartKeyError(f"fanart.tv refused the key (HTTP {response.status_code})")
        if response.status_code != 200:
            raise SourceFailedError(f"fanart.tv answered HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise SourceFailedError("fanart.tv sent an answer that is not JSON") from exc
        return parse_posters(data)

    async def download(self, candidate: PosterCandidate) -> httpx.Response:
        url = source_url(PROVIDER_FANART, candidate.ref, candidate.provider_meta, "working")
        return await get_image(self._client, url, retries=self._retries)
