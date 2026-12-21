"""The credential every ``/api`` route requires: the API key, or a session.

A session is made by signing in with the administrator's username and password
(:mod:`marquee.library.account`); sessions made with the key before there were accounts
stay valid until they end.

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

Developer mode (:mod:`marquee.library.app_settings`, stored only) lets a request without a
valid credential in, except one from another site (:func:`cross_site`), which answers 403:
without a key, that is what stops a page the owner visits from driving Marquee. It is read
the same way as the key (kept for :data:`KEY_CACHE_SECONDS`, at once when switched through
the API), and a database that does not answer reads as off. Showing or regenerating the key
needs a credential whatever the mode (:func:`require_credential`).

After ten requests with a missing or wrong credential within a minute from one client
address, that address gets 429 with ``Retry-After`` until the minute has passed
(:mod:`marquee.api.rate_limit`). A right credential is checked first and is never slowed.
Behind the web server every browser arrives from one address, so a run of wrong ones makes
other wrong ones wait, and never a right one. The health probes are outside ``/api`` and
are not counted.

A wrong password (at sign-in, or as the current password when changing it) counts as a
wrong key, and also in a count of its own (``app.state.wrong_passwords``, the same limits).
While that count makes an address wait, no password from it is checked at all
(:func:`password_wait`): a password can be guessed, a key cannot.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.api.rate_limit import WrongKeyLimiter
from marquee.library import api_access, app_settings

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
DEVELOPER_MODE_ON = (
    "AUTH | developer mode is on: /api needs no credential and /docs is served. Anyone who "
    "can reach this address can use Marquee. Turn it off on the Settings page, General tab"
)
CROSS_SITE = "a request from another site needs a credential while developer mode is on"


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


class ModeCache:
    """Whether developer mode is on, read again once older than ``ttl``. A read that fails
    is off and is not kept."""

    def __init__(
        self,
        ttl: float = KEY_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        fixed: bool | None = None,
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._fixed = fixed is not None
        self._value: bool | None = fixed
        self._at = clock()

    @property
    def cached(self) -> bool:
        """What was last read, without reading."""
        return bool(self._value)

    async def current(self, sessions: async_sessionmaker[AsyncSession]) -> bool:
        if self._value is not None and (self._fixed or self._clock() - self._at < self._ttl):
            return self._value
        try:
            async with sessions() as session:
                value = bool(await app_settings.read(session, "developer_mode"))
        except (SQLAlchemyError, OSError):
            return False
        self.set(value)
        return value

    def set(self, value: bool) -> None:
        self._value = value
        self._at = self._clock()


async def developer_mode(request: Request) -> bool:
    return await request.app.state.developer_mode.current(request.app.state.sessions)


def cross_site(request: Request) -> bool:
    """The browser says the request comes from another site: ``Sec-Fetch-Site`` other than
    ``same-origin`` or ``none``, or an ``Origin`` whose host and port are not the request's
    own. A client that sends neither (a script, ``curl``) is not another site. The web
    server drops ``Origin`` when it forwards (it checks it itself) and keeps
    ``Sec-Fetch-Site``, which says the same through it."""
    site = request.headers.get("sec-fetch-site")
    if site is not None and site.strip().lower() not in {"same-origin", "none"}:
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False
    own = (request.headers.get("host") or "").strip().lower()
    try:
        theirs = urlsplit(origin.strip()).netloc.lower()
    except ValueError:
        return True
    return not theirs or theirs != own


@dataclass(frozen=True)
class Credential:
    """What a request presented and was let in with; ``open`` is none, in developer mode."""

    kind: Literal["key", "session", "open"]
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


def waiting(request: Request) -> HTTPException | None:
    """429 while the request's address must wait after too many wrong credentials, without
    counting anything; None when it may try."""
    limiter: WrongKeyLimiter = request.app.state.wrong_keys
    wait = limiter.retry_after(_client_address(request))
    if wait > 0:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many requests with a missing or wrong API key; try again later",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    return None


def count_failure(request: Request) -> None:
    """Count one wrong or missing credential (or a refused attempt that is as good as one)
    from the request's address."""
    limiter: WrongKeyLimiter = request.app.state.wrong_keys
    client = _client_address(request)
    if limiter.fail(client):
        logger.warning(
            "API | %d requests with a missing or wrong key from %s within %.0f s; "
            "it is refused with 429 until that time has passed",
            limiter.max_failures,
            client,
            limiter.window_seconds,
        )


TOO_MANY_PASSWORDS = "Too many wrong passwords. Try again later."


def password_wait(request: Request) -> HTTPException | None:
    """429 while the request's address must wait after too many wrong passwords; None when
    a password from it may be checked. Its own count, apart from wrong keys: a run of
    forged session cookies (which count as wrong keys) never stops the owner signing in,
    while guessing a password is slowed even for a guess that would be right."""
    limiter: WrongKeyLimiter = request.app.state.wrong_passwords
    wait = limiter.retry_after(_client_address(request))
    if wait > 0:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=TOO_MANY_PASSWORDS,
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    return None


def wrong_password(request: Request, detail: str) -> HTTPException:
    """Count a wrong password, both as a wrong password and as a wrong key, and the answer
    to give: 401 without ``WWW-Authenticate`` (the request's own credential, if any, was
    fine), or 429 once either count makes the address wait."""
    limiter: WrongKeyLimiter = request.app.state.wrong_passwords
    client = _client_address(request)
    if limiter.fail(client):
        logger.warning(
            "API | %d wrong passwords from %s within %.0f s; no password from it is checked "
            "until that time has passed",
            limiter.max_failures,
            client,
            limiter.window_seconds,
        )
    return refuse(request, detail, challenge=False)


def refuse(
    request: Request,
    detail: str = "missing or invalid API key",
    *,
    challenge: bool = True,
) -> HTTPException:
    """Count one wrong or missing credential from the request's address, and the answer to
    give: 429 while that address must wait, else 401. ``challenge`` False leaves out
    ``WWW-Authenticate``: for a wrong password that is not the request's credential."""
    wait = waiting(request)
    if wait is not None:
        return wait
    count_failure(request)
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"} if challenge else None,
    )


async def require_credential(request: Request, value: Presented) -> Credential:
    """Allow the request only with the key or a live session, whatever the mode."""
    if value is not None:
        credential = await check(request, value)
        if credential is not None:
            return credential
    raise refuse(request)


async def require_access(request: Request, value: Presented) -> Credential:
    """Every other ``/api`` route: the key or a live session, or, while developer mode is
    on, nothing, unless the request comes from another site (403). In developer mode a wrong
    credential is not counted: there is nothing to refuse."""
    if value is not None:
        credential = await check(request, value)
        if credential is not None:
            return credential
    if await developer_mode(request):
        if cross_site(request):
            raise HTTPException(status.HTTP_403_FORBIDDEN, CROSS_SITE)
        return Credential("open")
    raise refuse(request)


Caller = Annotated[Credential, Depends(require_credential)]
Access = Annotated[Credential, Depends(require_access)]
AccessDependency = Depends(require_access)
"""For a route mounted outside the protected router that needs what every other route
needs."""
