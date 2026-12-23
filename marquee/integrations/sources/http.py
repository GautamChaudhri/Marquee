"""How Marquee introduces itself to a poster source, waits when it is asked to, and
asks for an image."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from marquee import __version__

USER_AGENT = f"Marquee/{__version__} (poster selection for a personal movie library)"
"""Mediux asks every integration to name itself; fanart.tv gets the same."""

RETRY_AFTER_DEFAULT_S = 10.0
"""Mediux counts five requests for one address in ten seconds: waiting ten clears it."""
RETRY_AFTER_MAX_S = 30.0
"""A run does not wait longer than this for one answer; past it the source is left out."""


def retry_after_seconds(response: httpx.Response, now: datetime | None = None) -> float:
    """How long a 429 asks to wait: its ``Retry-After`` (seconds or a date), else the
    default; never more than :data:`RETRY_AFTER_MAX_S`."""
    value = response.headers.get("retry-after", "").strip()
    seconds = RETRY_AFTER_DEFAULT_S
    if value.isdigit():
        seconds = float(value)
    elif value:
        try:
            when = parsedate_to_datetime(value)
            seconds = (when - (now or datetime.now(UTC))).total_seconds()
        except (TypeError, ValueError):
            seconds = RETRY_AFTER_DEFAULT_S
    return max(0.0, min(seconds, RETRY_AFTER_MAX_S))


class TooManyRequestsError(httpx.HTTPStatusError):
    """The source kept answering 429 after waiting as it asked."""

    plain_message = True


async def get(
    client: httpx.AsyncClient,
    url: str,
    *,
    retries: int = 2,
    sleep: Any = asyncio.sleep,
    **kwargs: Any,
) -> httpx.Response:
    """One GET with Marquee's ``User-Agent``; a 429 waits as asked and tries again, at most
    ``retries`` more times. Other answers are returned as they are."""
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    for attempt in range(retries + 1):
        response = await client.get(url, headers=headers, **kwargs)
        if response.status_code != 429:
            return response
        if attempt == retries:
            break
        await sleep(retry_after_seconds(response))
    raise TooManyRequestsError(
        "Rate limited (HTTP 429)",
        request=response.request,
        response=response,
    )


async def get_image(client: httpx.AsyncClient, url: str, *, retries: int = 2) -> httpx.Response:
    """The answer for one image; HTTP errors raise. The caller passes it through
    :func:`marquee.fs.download_guard.ensure_image_response` before keeping a byte of it."""
    response = await get(client, url, retries=retries)
    response.raise_for_status()
    return response
