"""Clients for the API, run in-process with its lifespan."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from marquee.api.app import create_app
from marquee.api.auth import KeyCache
from marquee.config import settings

API_KEY = "test-api-key-value"
ADMIN_USERNAME = "owner"
ADMIN_PASSWORD = "test-admin-password"
# Nothing listens on port 1: the engine fails at once, without a timeout.
UNREACHABLE_DATABASE = "postgresql+psycopg://marquee:unused@127.0.0.1:1/marquee"


@pytest.fixture(autouse=True)
def _fresh_backup_check() -> None:
    """The worker route keeps the backup check for a minute; each test starts without it."""
    from marquee.api import issues

    issues.backup_cache.drop()


@pytest.fixture
def api_key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "API_KEY", SecretStr(API_KEY))
    return API_KEY


async def _client(
    database_url: str, api_keys: KeyCache | None = None
) -> AsyncIterator[AsyncClient]:
    app = create_app(database_url=database_url, api_keys=api_keys)
    # httpx's ASGI transport does not run the lifespan; run it around the client.
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest.fixture
async def offline_client(api_key: str) -> AsyncIterator[AsyncClient]:
    """The API with a database that does not answer: for what needs no rows. It holds the
    key as if it had read it from the database."""
    async for client in _client(UNREACHABLE_DATABASE, KeyCache(fixed=api_key)):
        yield client


class _KeyClock:
    """``time.monotonic``, plus ``ahead`` seconds."""

    def __init__(self) -> None:
        self.ahead = 0.0

    def __call__(self) -> float:
        return time.monotonic() + self.ahead


@pytest.fixture
def _key_clock() -> _KeyClock:
    return _KeyClock()


@pytest.fixture
def age_key(_key_clock: _KeyClock) -> Callable[[float], None]:
    """Ages the ``client`` fixture's cached key by the seconds given, without waiting."""

    def age(seconds: float) -> None:
        _key_clock.ahead += seconds

    return age


@pytest.fixture
async def client(
    api_key: str, database_url: str, db_engine: object, _key_clock: _KeyClock
) -> AsyncIterator[AsyncClient]:
    """The API on the test database; ``db_engine`` empties the tables afterwards.

    The key is read, and stored, on the first request rather than at start. Many tests point
    ``DATA_DIR`` at a folder of their own after this fixture has started the API, and the key
    is encrypted with the key file in the data folder in use when it is stored: stored at
    start, it could not be read once the cache's five seconds were up."""
    async for client in _client(database_url, KeyCache(clock=_key_clock)):
        yield client


@pytest.fixture
async def admin(db_engine: object) -> tuple[str, str]:
    """The administrator account, made as setup makes it: its username and password."""
    from marquee.db.engine import create_session_factory
    from marquee.library import account

    async with create_session_factory(db_engine)() as session:  # type: ignore[arg-type]
        await account.create(session, ADMIN_USERNAME, ADMIN_PASSWORD)
    return ADMIN_USERNAME, ADMIN_PASSWORD
