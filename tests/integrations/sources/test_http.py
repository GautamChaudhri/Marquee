from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from marquee.integrations.sources.http import (
    RETRY_AFTER_MAX_S,
    USER_AGENT,
    TooManyRequestsError,
    get,
    retry_after_seconds,
)


def _response(headers: dict[str, str]) -> httpx.Response:
    return httpx.Response(429, headers=headers, request=httpx.Request("GET", "https://x/"))


def test_retry_after_in_seconds_a_date_or_missing() -> None:
    assert retry_after_seconds(_response({"retry-after": "3"})) == 3.0
    assert retry_after_seconds(_response({})) == 10.0
    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)
    when = {"retry-after": "Sat, 19 Dec 2026 12:00:05 GMT"}
    assert retry_after_seconds(_response(when), now) == 5.0
    assert retry_after_seconds(_response({"retry-after": "9999"})) == RETRY_AFTER_MAX_S


async def test_a_429_waits_as_asked_and_tries_again_with_marquees_name() -> None:
    seen: list[str] = []
    answers = iter([httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(200)])

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return next(answers)

    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await get(client, "https://api.example/x", sleep=sleep)
    assert response.status_code == 200
    assert waits == [2.0]
    assert seen == [USER_AGENT, USER_AGENT]


async def test_a_source_that_keeps_answering_429_raises() -> None:
    async def sleep(_seconds: float) -> None:
        return None

    transport = httpx.MockTransport(lambda _r: httpx.Response(429))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TooManyRequestsError):
            await get(client, "https://api.example/x", retries=1, sleep=sleep)
