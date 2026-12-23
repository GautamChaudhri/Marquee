"""Developer mode: a stored switch that lets /api in without a credential, except from
another site, and serves /docs while it is on."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api.app import create_app
from marquee.api.auth import ModeCache
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.db.engine import create_session_factory
from marquee.library import app_settings

pytestmark = pytest.mark.db


@asynccontextmanager
async def _api(database_url: str, mode: ModeCache | None = None) -> AsyncIterator[AsyncClient]:
    app = create_app(database_url=database_url, developer_mode=mode)
    transport = ASGITransport(app=app, client=("10.0.0.5", 40000))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://marquee.test") as client,
    ):
        yield client


async def _turn(client: AsyncClient, on: bool, headers: dict[str, str] | None = None) -> int:
    answer = await client.put("/api/settings", json={"developer_mode": on}, headers=headers)
    return answer.status_code


async def test_it_is_off_until_turned_on_and_turning_it_on_needs_a_credential(
    database_url: str, db_engine: AsyncEngine, api_key: str
) -> None:
    async with _api(database_url) as client:
        assert (await client.get("/api/movies")).status_code == 401
        assert (await client.get("/api/auth/state")).json() == {
            "required": True,
            "valid": False,
            "account_exists": False,
            "setup_complete": False,
        }
        assert await _turn(client, True) == 401
        assert await _turn(client, True, {"X-Api-Key": api_key}) == 200
        assert (await client.get("/api/movies")).status_code == 200
        assert (await client.get("/api/auth/state")).json() == {
            "required": False,
            "valid": False,
            "account_exists": False,
            "setup_complete": False,
        }
        # Turning it off needs nothing while it is on; then the key is needed again.
        assert await _turn(client, False) == 200
        assert (await client.get("/api/movies")).status_code == 401
    async with create_session_factory(db_engine)() as session:
        assert await app_settings.read(session, "developer_mode") is False


async def test_a_request_from_another_site_is_refused_without_a_credential(
    database_url: str, db_engine: AsyncEngine, api_key: str
) -> None:
    async with _api(database_url, ModeCache(fixed=True)) as client:
        for headers in (
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
            {"Origin": "http://attacker.test"},
            {"Origin": "http://marquee.test:8080"},
            {"Origin": "null"},
        ):
            answer = await client.post("/api/sync", headers=headers)
            assert answer.status_code == 403, headers
            assert answer.json()["detail"] == "Missing or invalid API key"
        # Its own site, a browser's own navigation, and a script are let in.
        for headers in (
            {"Sec-Fetch-Site": "same-origin", "Origin": "http://marquee.test"},
            {"Sec-Fetch-Site": "none"},
            {},
        ):
            assert (await client.get("/api/movies", headers=headers)).status_code == 200
        # With a credential, the mode does not matter.
        crossed = {"Sec-Fetch-Site": "cross-site", "X-Api-Key": api_key}
        assert (await client.get("/api/movies", headers=crossed)).status_code == 200


async def test_the_documentation_follows_the_switch_at_once(
    database_url: str, db_engine: AsyncEngine, api_key: str
) -> None:
    async with _api(database_url) as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404
        assert await _turn(client, True, {"X-Api-Key": api_key}) == 200
        docs = await client.get("/docs")
        assert docs.status_code == 200 and "/openapi.json" in docs.text
        assert (await client.get("/openapi.json")).json()["info"]["title"] == "Marquee"
        assert await _turn(client, False) == 200
        assert (await client.get("/docs")).status_code == 404


async def test_the_key_stays_behind_a_credential_and_its_end_is_not_shown(
    database_url: str, db_engine: AsyncEngine, api_key: str
) -> None:
    async with _api(database_url) as client:
        before = (await client.get("/api/settings", headers={"X-Api-Key": api_key})).json()
        assert before["api_key_hint"] == api_key[-4:]
        assert await _turn(client, True, {"X-Api-Key": api_key}) == 200
        assert (await client.get("/api/auth/api-key")).status_code == 401
        assert (await client.post("/api/auth/api-key/regenerate")).status_code == 401
        assert (await client.get("/api/settings")).json()["api_key_hint"] == ""
        shown = await client.get("/api/auth/api-key", headers={"X-Api-Key": api_key})
        assert shown.json() == {"key": api_key}


async def test_a_wrong_credential_is_not_counted_while_it_is_on(
    database_url: str, db_engine: AsyncEngine
) -> None:
    app = create_app(
        database_url=database_url,
        developer_mode=ModeCache(fixed=True),
        wrong_keys=WrongKeyLimiter(max_failures=3),
    )
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        for _ in range(10):
            wrong = {"X-Api-Key": "not-the-key"}
            assert (await client.get("/api/movies", headers=wrong)).status_code == 200
            assert (await client.get("/api/auth/state", headers=wrong)).status_code == 200


async def test_the_api_warns_at_start_and_when_it_is_switched_on(
    database_url: str, db_engine: AsyncEngine, api_key: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    async with _api(database_url) as client:
        assert "developer mode is on" not in caplog.text
        assert await _turn(client, True, {"X-Api-Key": api_key}) == 200
        assert caplog.text.count("developer mode is on") == 1
        # Saving it on again says nothing more.
        assert await _turn(client, True) == 200
        assert caplog.text.count("developer mode is on") == 1
        issues = (await client.get("/api/worker")).json()["issues"]
        assert issues[0]["kind"] == "developer_mode"
    caplog.clear()
    async with _api(database_url):
        assert "developer mode is on" in caplog.text
    assert api_key not in caplog.text


async def test_a_switch_from_elsewhere_applies_within_seconds() -> None:
    now = [0.0]
    stored = [False]
    mode = ModeCache(ttl=5.0, clock=lambda: now[0])

    class _Session:
        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    async def _read(_session: object, _key: str) -> bool:
        return stored[0]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(app_settings, "read", _read)
        assert await mode.current(lambda: _Session()) is False  # type: ignore[arg-type]
        stored[0] = True
        now[0] = 4.0
        assert await mode.current(lambda: _Session()) is False  # type: ignore[arg-type]
        now[0] = 5.5
        assert await mode.current(lambda: _Session()) is True  # type: ignore[arg-type]


async def test_a_database_that_does_not_answer_reads_as_off() -> None:
    app = create_app(database_url="postgresql+psycopg://u:p@127.0.0.1:1/x")
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/api/movies")).status_code == 401
