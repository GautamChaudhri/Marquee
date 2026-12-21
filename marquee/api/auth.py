"""The credential every ``/api`` route requires: the API key, or a session made with it.

A credential is presented as ``Authorization: Bearer <value>`` or ``X-Api-Key: <value>``,
never in a query string (query strings end up in logs). The value is the API key, compared
in constant time, or a session token (it starts with
:data:`marquee.library.api_access.SESSION_PREFIX`), looked up by its SHA-256: one database
lookup at most per request. There is no bypass for debug mode or loopback clients.

The key is read from the database (:mod:`marquee.library.api_access`) and kept for
:data:`KEY_CACHE_SECONDS`, so a key regenerated from the command line applies within that
time; one regenerated through the API applies at once. When the key cannot be read (the
database does not answer, or the key file was replaced), a request that presents a
credential answers 503.

After ten requests with a missing or wrong credential within a minute from one client
address, that address gets 429 with ``Retry-After`` until the minute has passed
(:mod:`marquee.api.rate_limit`). A right credential is checked first and is never slowed.
Behind the web server every browser arrives from one address, so a run of wrong ones makes
other wrong ones wait, and never a right one. The health probes are outside ``/api`` and
are not counted.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.api.rate_limit import WrongKeyLimiter
from marquee.library import api_access

logger = logging.getLogger(__name__)

KEY_CACHE_SECONDS = 5.0

# Declared as security schemes so the OpenAPI schema documents both header forms.
_bearer = HTTPBearer(
    auto_error=False, description="Authorization: Bearer <the API key or a session token>"
)
_api_key_header = APIKeyHeader(
    name="X-Api-Key", auto_error=False, description="The API key or a session token"
)

NO_DATABASE = "the API key cannot be read: the database does not answer"


class KeyCache:
    """The API key, read again from the database once it is older than ``ttl``."""

    def __init__(
        self,
        ttl: float = KEY_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        fixed: str | None = None,
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._fixed = fixed is not None
        self._value: str | None = fixed
        self._at = clock()

    async def current(self, sessions: async_sessionmaker[AsyncSession]) -> str:
        """The key; raises ``HTTPException`` 503 when it cannot be read."""
        if self._value is not None and (self._fixed or self._clock() - self._at < self._ttl):
            return self._value
        try:
            async with sessions() as session:
                value = await api_access.ensure_key(session)
        except api_access.KeyUnavailableError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        except (SQLAlchemyError, OSError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NO_DATABASE) from exc
        self.set(value)
        return value

    def set(self, value: str) -> None:
        self._value = value
        self._at = self._clock()


@dataclass(frozen=True)
class Credential:
    """What a request presented and was let in with."""

    kind: Literal["key", "session"]
    token_sha256: bytes | None = None
    """For a session, its token's SHA-256 (what a regenerate keeps)."""


async def presented(
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    header: Annotated[str | None, Depends(_api_key_header)],
) -> str | None:
    """The credential the request presented, if any."""
    if bearer is not None and bearer.credentials.strip():
        return bearer.credentials.strip()
    if header is not None and header.strip():
        return header.strip()
    return None


Presented = Annotated[str | None, Depends(presented)]


def _client_address(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


async def check(request: Request, value: str) -> Credential | None:
    """The credential ``value`` is, or None when it is neither the key nor a live session.
    Raises 503 when the key or the sessions cannot be read."""
    if len(value) > api_access.MAX_PRESENTED:
        return None
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    if api_access.is_session_token(value):
        try:
            async with sessions() as session:
                if await api_access.session_valid(session, value):
                    return Credential("session", api_access.digest(value))
        except (SQLAlchemyError, OSError) as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NO_DATABASE) from exc
    key = await request.app.state.api_keys.current(sessions)
    if api_access.key_matches(value, key):
        return Credential("key")
    return None


def refuse(request: Request, detail: str = "missing or invalid API key") -> HTTPException:
    """Count one wrong or missing credential from the request's address, and the answer to
    give: 429 while that address must wait, else 401."""
    limiter: WrongKeyLimiter = request.app.state.wrong_keys
    client = _client_address(request)
    wait = limiter.retry_after(client)
    if wait > 0:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many requests with a missing or wrong API key; try again later",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    if limiter.fail(client):
        logger.warning(
            "API | %d requests with a missing or wrong key from %s within %.0f s; "
            "it is refused with 429 until that time has passed",
            limiter.max_failures,
            client,
            limiter.window_seconds,
        )
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_credential(request: Request, value: Presented) -> Credential:
    """Allow the request only with the key or a live session."""
    if value is not None:
        credential = await check(request, value)
        if credential is not None:
            return credential
    raise refuse(request)


Caller = Annotated[Credential, Depends(require_credential)]
