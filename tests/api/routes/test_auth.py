"""Signing in and out, the state route, and the API key routes."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api.app import create_app
from marquee.api.auth import KeyCache
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, AuthSession
from marquee.library import account, api_access

pytestmark = pytest.mark.db

WEB_SERVER = "172.18.0.5"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def _from(
    database_url: str,
    limiter: WrongKeyLimiter | None = None,
    keys: KeyCache | None = None,
    passwords: WrongKeyLimiter | None = None,
) -> AsyncIterator[AsyncClient]:
    """The API as the web server reaches it: every browser behind one address."""
    app = create_app(
        database_url=database_url, wrong_keys=limiter, api_keys=keys, wrong_passwords=passwords
    )
    transport = ASGITransport(app=app, client=(WEB_SERVER, 40000))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


def _pair(admin: tuple[str, str]) -> dict[str, str]:
    return {"username": admin[0], "password": admin[1]}


async def _sign_in(client: AsyncClient, admin: tuple[str, str]) -> str:
    response = await client.post("/api/auth/sessions", json=_pair(admin))
    assert response.status_code == 201, response.text
    return response.json()["token"]


async def test_signing_in_returns_a_session_that_opens_every_route(
    client: AsyncClient, admin: tuple[str, str], db_engine: AsyncEngine
) -> None:
    before = datetime.now(UTC)
    response = await client.post("/api/auth/sessions", json=_pair(admin))
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"token", "expires_at"}
    token = body["token"]
    assert token.startswith("mqs_")
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=29, hours=23) < expires - before <= timedelta(days=30, seconds=5)
    # Both header forms, like the key.
    assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 200
    assert (await client.get("/api/movies", headers={"X-Api-Key": token})).status_code == 200
    # Only the token's SHA-256 is stored.
    async with create_session_factory(db_engine)() as session:
        rows = (await session.scalars(select(AuthSession))).all()
    assert [row.token_sha256 for row in rows] == [api_access.digest(token)]


async def test_a_wrong_password_signs_nothing_in_and_counts(
    admin: tuple[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    clock = _Clock()
    keys = WrongKeyLimiter(clock=clock)
    passwords = WrongKeyLimiter(clock=clock)
    async for client in _from(database_url, keys, passwords=passwords):
        wrongs = [
            {"username": admin[0], "password": "not-the-password"},
            {"username": "someone", "password": admin[1]},
        ]
        for attempt in range(10):
            wrong = await client.post("/api/auth/sessions", json=wrongs[attempt % 2])
            assert wrong.status_code == 401
            assert wrong.json() == {"detail": "Invalid username or password."}
            # Not the request's credential: no challenge to present another.
            assert "www-authenticate" not in wrong.headers
        assert len(keys) == 1
        refused = await client.post("/api/auth/sessions", json=wrongs[0])
        assert refused.status_code == 429
        # Unlike a key, a right password waits too: guessing is slowed for good.
        right = await client.post("/api/auth/sessions", json=_pair(admin))
        assert right.status_code == 429
        assert "retry-after" in right.headers
        clock.now += 61
        assert (await client.post("/api/auth/sessions", json=_pair(admin))).status_code == 201


async def test_a_burst_past_the_queue_is_429_and_counts_as_no_wrong_password(
    database_url: str, admin: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    limiter, passwords = WrongKeyLimiter(), WrongKeyLimiter()
    release = threading.Event()
    real = account._derive

    def held(password: str, salt: bytes, cost: account.Cost) -> bytes:
        assert release.wait(30)
        return real(password, salt, cost)

    async for client in _from(database_url, limiter, passwords=passwords):
        monkeypatch.setattr(account, "_derive", held)
        places = account.HASHES_AT_ONCE + account.HASHES_WAITING
        burst = [
            asyncio.create_task(client.post("/api/auth/sessions", json=_pair(admin)))
            for _ in range(places + 5)
        ]
        try:
            # Those with no place are answered while the rest still wait.
            first = asyncio.as_completed(burst, timeout=30)
            refused = [await next(first) for _ in range(5)]
        finally:
            release.set()
        answers = await asyncio.gather(*burst)
        assert [answer.status_code for answer in refused] == [429] * 5
        assert all(answer.headers["Retry-After"] == "3" for answer in refused)
        assert refused[0].json() == {
            "detail": "Too many passwords are being checked. Try again shortly."
        }
        assert [answer.status_code for answer in answers].count(201) == places
        assert len(limiter) == len(passwords) == 0


async def test_the_username_is_not_case_sensitive(
    client: AsyncClient, admin: tuple[str, str]
) -> None:
    body = {"username": f"  {admin[0].upper()} ", "password": admin[1]}
    assert (await client.post("/api/auth/sessions", json=body)).status_code == 201


async def test_the_key_no_longer_signs_in(client: AsyncClient, admin: tuple[str, str]) -> None:
    # The key in the body was the old sign-in; it is a script's credential now.
    api_key = "test-api-key-value"
    response = await client.post("/api/auth/sessions", json={"key": api_key})
    assert response.status_code == 422
    assert api_key not in response.text
    as_password = {"username": admin[0], "password": api_key}
    assert (await client.post("/api/auth/sessions", json=as_password)).status_code == 401
    # In a header, it still opens every route.
    assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200


async def test_signing_in_before_an_account_exists_is_409(client: AsyncClient) -> None:
    response = await client.post(
        "/api/auth/sessions", json={"username": "owner", "password": "a password"}
    )
    assert response.status_code == 409
    assert response.json() == {"detail": "No account exists. Finish setup first."}


async def test_a_password_in_a_refused_body_is_not_repeated(client: AsyncClient) -> None:
    long_password = "p" * 2000
    response = await client.post(
        "/api/auth/sessions", json={"username": "owner", "password": long_password}
    )
    assert response.status_code == 422
    assert long_password not in response.text
    assert (await client.post("/api/auth/sessions", json={})).status_code == 422


async def test_forged_cookies_never_stop_a_sign_in(
    admin: tuple[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    # Every browser reaches the API through the web server's one address, and a forged
    # session cookie counts as a wrong key there. The owner can still sign in.
    limiter = WrongKeyLimiter(clock=_Clock())
    async for client in _from(database_url, limiter):
        for _ in range(12):
            await client.get("/api/movies", headers=_bearer("mqs_forged-cookie-value"))
        assert (await client.get("/api/movies", headers=_bearer("mqs_x"))).status_code == 429
        assert (await client.post("/api/auth/sessions", json=_pair(admin))).status_code == 201


async def test_signing_out_ends_the_session_for_good(
    client: AsyncClient, api_key: str, admin: tuple[str, str]
) -> None:
    token = await _sign_in(client, admin)
    other = await _sign_in(client, admin)
    response = await client.delete("/api/auth/sessions/current", headers=_bearer(token))
    assert response.status_code == 204
    assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 401
    assert (
        await client.delete("/api/auth/sessions/current", headers=_bearer(token))
    ).status_code == 401
    assert (await client.get("/api/movies", headers=_bearer(other))).status_code == 200
    # The key ends nothing, and nothing presented is a 401.
    assert (
        await client.delete("/api/auth/sessions/current", headers={"X-Api-Key": api_key})
    ).status_code == 204
    assert (await client.delete("/api/auth/sessions/current")).status_code == 401


async def test_an_expired_session_is_refused_and_counts(
    admin: tuple[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    limiter = WrongKeyLimiter(clock=_Clock())
    async for client in _from(database_url, limiter):
        token = await _sign_in(client, admin)
        async with create_session_factory(db_engine)() as session:
            await session.execute(
                update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await session.commit()
        assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 401
    assert len(limiter) == 1


async def test_a_made_up_session_token_is_refused(
    client: AsyncClient, admin: tuple[str, str]
) -> None:
    token = await _sign_in(client, admin)
    forged = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert (await client.get("/api/movies", headers=_bearer(forged))).status_code == 401
    assert (await client.get("/api/movies", headers=_bearer("mqs_"))).status_code == 401
    assert (await client.get("/api/movies", headers=_bearer("mqs_" + "x" * 600))).status_code == 401


async def test_the_state_says_only_what_the_web_server_needs(
    client: AsyncClient, api_key: str, db_engine: AsyncEngine
) -> None:
    anonymous = await client.get("/api/auth/state")
    assert anonymous.status_code == 200
    assert anonymous.json() == {
        "required": True,
        "valid": False,
        "account_exists": False,
        "setup_complete": False,
    }
    assert (await client.get("/api/auth/state", headers={"X-Api-Key": api_key})).json() == {
        "required": True,
        "valid": True,
        "account_exists": False,
        "setup_complete": False,
    }
    async with create_session_factory(db_engine)() as session:
        await account.create(session, "owner", "a password here")
        session.add(AppSetting(key="setup_completed_at", value=datetime.now(UTC).isoformat()))
        await session.commit()
    token = await _sign_in(client, ("owner", "a password here"))
    signed_in = (await client.get("/api/auth/state", headers=_bearer(token))).json()
    assert signed_in == {
        "required": True,
        "valid": True,
        "account_exists": True,
        "setup_complete": True,
    }
    wrong = await client.get("/api/auth/state", headers=_bearer("mqs_not-a-session"))
    assert wrong.json()["valid"] is False
    # Nothing about the key, the account's name, the version, or the installation.
    anonymous = await client.get("/api/auth/state")
    assert api_key[-4:] not in anonymous.text
    assert "owner" not in anonymous.text


async def test_the_state_answers_503_without_a_database(offline_client: AsyncClient) -> None:
    response = await offline_client.get("/api/auth/state")
    assert response.status_code == 503


async def test_the_state_is_no_faster_a_way_to_try_keys(
    api_key: str, database_url: str, db_engine: AsyncEngine
) -> None:
    limiter = WrongKeyLimiter(clock=_Clock())
    async for client in _from(database_url, limiter):
        # Asking without a credential is not a wrong key.
        for _ in range(15):
            assert (await client.get("/api/auth/state")).status_code == 200
        for _ in range(10):
            response = await client.get("/api/auth/state", headers={"X-Api-Key": "guess"})
            assert response.json()["valid"] is False
        refused = await client.get("/api/auth/state", headers={"X-Api-Key": "guess"})
        assert refused.status_code == 429
        assert "retry-after" in refused.headers
        right = await client.get("/api/auth/state", headers={"X-Api-Key": api_key})
        assert right.json()["valid"] is True


async def test_behind_one_address_a_run_of_wrong_tokens_never_stops_a_right_one(
    api_key: str, admin: tuple[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    # Every browser reaches the API through the web server's one address. Someone sending
    # forged cookies fills that address's allowance; the signed-in owner is not slowed.
    limiter = WrongKeyLimiter(clock=_Clock())
    async for client in _from(database_url, limiter):
        token = await _sign_in(client, admin)
        for _ in range(12):
            await client.get("/api/movies", headers=_bearer("mqs_forged-cookie-value"))
        assert (await client.get("/api/movies", headers=_bearer("mqs_x"))).status_code == 429
        assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 200
        assert (await client.get("/api/auth/state", headers=_bearer(token))).json()["valid"]
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200


async def test_the_key_is_shown_only_to_a_caller_with_a_credential(
    client: AsyncClient, api_key: str, admin: tuple[str, str]
) -> None:
    assert (await client.get("/api/auth/api-key")).status_code == 401
    assert (
        await client.get("/api/auth/api-key", headers={"X-Api-Key": "not-the-key"})
    ).status_code == 401
    token = await _sign_in(client, admin)
    response = await client.get("/api/auth/api-key", headers=_bearer(token))
    assert response.status_code == 200
    assert response.json() == {"key": api_key}
    assert response.headers["cache-control"] == "no-store"


async def test_regenerating_keeps_the_callers_session_and_ends_the_rest(
    client: AsyncClient, api_key: str, admin: tuple[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    mine = await _sign_in(client, admin)
    other = await _sign_in(client, admin)
    assert (await client.post("/api/auth/api-key/regenerate")).status_code == 401
    with caplog.at_level(logging.DEBUG):
        response = await client.post("/api/auth/api-key/regenerate", headers=_bearer(mine))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    new = response.json()["key"]
    assert new != api_key
    assert new not in caplog.text
    # At once: the old key is refused and the new one works.
    assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 401
    assert (await client.get("/api/movies", headers={"X-Api-Key": new})).status_code == 200
    assert (await client.get("/api/movies", headers=_bearer(mine))).status_code == 200
    assert (await client.get("/api/movies", headers=_bearer(other))).status_code == 401
    # The hint follows.
    settings_answer = await client.get("/api/settings", headers=_bearer(mine))
    assert settings_answer.json()["api_key_hint"] == new[-4:]


async def test_regenerating_with_the_key_signs_every_browser_out(
    client: AsyncClient, api_key: str, admin: tuple[str, str]
) -> None:
    token = await _sign_in(client, admin)
    response = await client.post("/api/auth/api-key/regenerate", headers={"X-Api-Key": api_key})
    assert response.status_code == 200
    assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 401


async def test_a_key_regenerated_elsewhere_applies_once_the_cached_one_is_old(
    api_key: str, database_url: str, db_engine: AsyncEngine
) -> None:
    clock = _Clock()
    async for client in _from(database_url, keys=KeyCache(ttl=5.0, clock=clock)):
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200
        async with create_session_factory(db_engine)() as session:
            new = await api_access.regenerate(session)
        # The command line's regenerate: within the cache's five seconds the old key still
        # works here, and after them only the new one.
        clock.now += 4.9
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200
        clock.now += 0.2
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 401
        assert (await client.get("/api/movies", headers={"X-Api-Key": new})).status_code == 200


async def test_the_environments_key_is_a_starting_value_only(
    api_key: str, database_url: str, db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async for client in _from(database_url):
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200
    monkeypatch.setattr(settings, "API_KEY", SecretStr("a-new-environment-line"))
    async for client in _from(database_url):
        assert (await client.get("/api/movies", headers={"X-Api-Key": api_key})).status_code == 200
        refused = await client.get("/api/movies", headers={"X-Api-Key": "a-new-environment-line"})
        assert refused.status_code == 401


async def test_a_generated_key_is_announced_without_being_logged(
    database_url: str,
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "API_KEY", None)
    with caplog.at_level(logging.DEBUG):
        async for client in _from(database_url):
            await client.get("/api/auth/state")
    async with create_session_factory(db_engine)() as session:
        key = await api_access.ensure_key(session)
    assert "marquee api-key show" in caplog.text
    assert key not in caplog.text


async def test_a_session_token_the_key_and_the_password_never_reach_the_log(
    client: AsyncClient, api_key: str, admin: tuple[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        token = await _sign_in(client, admin)
        await client.post("/api/auth/sessions", json={"username": "x", "password": "guess-one"})
        await client.get("/api/movies", headers=_bearer(token))
        await client.get("/api/auth/api-key", headers=_bearer(token))
        await client.delete("/api/auth/sessions/current", headers=_bearer(token))
    assert token not in caplog.text
    assert token.removeprefix("mqs_") not in caplog.text
    assert api_key not in caplog.text
    assert admin[1] not in caplog.text
    assert "guess-one" not in caplog.text


async def test_settings_carry_the_keys_last_four_characters_only(
    client: AsyncClient, api_key: str
) -> None:
    answer = await client.get("/api/settings", headers={"X-Api-Key": api_key})
    assert answer.json()["api_key_hint"] == api_key[-4:]
    assert api_key not in answer.text


async def test_a_session_token_in_the_query_string_is_refused(
    client: AsyncClient, admin: tuple[str, str]
) -> None:
    token = await _sign_in(client, admin)
    for name in ("token", "session", "api_key", "access_token"):
        assert (await client.get("/api/movies", params={name: token})).status_code == 401
    assert (await client.get("/api/auth/state", params={"token": token})).json()["valid"] is False
