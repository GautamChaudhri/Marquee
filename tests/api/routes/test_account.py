"""The account's routes on the Settings page: read, rename, change the password."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api.app import create_app
from marquee.api.auth import KeyCache
from marquee.api.rate_limit import WrongKeyLimiter

pytestmark = pytest.mark.db


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


async def _sign_in(client: AsyncClient, username: str, password: str) -> str:
    response = await client.post(
        "/api/auth/sessions", json={"username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()["token"]


async def test_the_account_needs_a_credential(client: AsyncClient, admin: tuple[str, str]) -> None:
    assert (await client.get("/api/account")).status_code == 401
    assert (await client.put("/api/account", json={"username": "x"})).status_code == 401
    body = {"current_password": admin[1], "new_password": "another password"}
    assert (await client.put("/api/account/password", json=body)).status_code == 401


async def test_reading_and_renaming(client: AsyncClient, admin: tuple[str, str]) -> None:
    token = await _sign_in(client, *admin)
    info = (await client.get("/api/account", headers=_bearer(token))).json()
    assert info["username"] == admin[0]
    assert set(info) == {"username", "password_changed_at"}
    renamed = await client.put(
        "/api/account", json={"username": " Projectionist "}, headers=_bearer(token)
    )
    assert renamed.status_code == 200
    assert renamed.json()["username"] == "Projectionist"
    # Renaming signs nobody out, and the new name signs in.
    assert (await client.get("/api/account", headers=_bearer(token))).status_code == 200
    await _sign_in(client, "projectionist", admin[1])
    blank = await client.put("/api/account", json={"username": "  "}, headers=_bearer(token))
    assert blank.status_code == 422
    assert blank.json() == {"detail": "Username: required."}


async def test_without_an_account_the_routes_say_so(client: AsyncClient, api_key: str) -> None:
    headers = {"X-Api-Key": api_key}
    assert (await client.get("/api/account", headers=headers)).status_code == 404
    renamed = await client.put("/api/account", json={"username": "x"}, headers=headers)
    assert renamed.status_code == 404


async def test_changing_the_password_keeps_the_callers_session_only(
    client: AsyncClient, admin: tuple[str, str]
) -> None:
    mine = await _sign_in(client, *admin)
    other = await _sign_in(client, *admin)
    body = {"current_password": admin[1], "new_password": "the next password"}
    response = await client.put("/api/account/password", json=body, headers=_bearer(mine))
    assert response.status_code == 200
    assert response.json() == {"signed_out": 1}
    assert (await client.get("/api/movies", headers=_bearer(mine))).status_code == 200
    assert (await client.get("/api/movies", headers=_bearer(other))).status_code == 401
    await _sign_in(client, admin[0], "the next password")
    refused = await client.post(
        "/api/auth/sessions", json={"username": admin[0], "password": admin[1]}
    )
    assert refused.status_code == 401


async def test_a_refused_new_password_says_why(client: AsyncClient, admin: tuple[str, str]) -> None:
    token = await _sign_in(client, *admin)
    body = {"current_password": admin[1], "new_password": "short"}
    response = await client.put("/api/account/password", json=body, headers=_bearer(token))
    assert response.status_code == 422
    assert response.json() == {"detail": "Password: 8 characters minimum."}


async def test_a_wrong_current_password_is_401_without_a_challenge_and_counts(
    api_key: str, admin: tuple[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    clock = _Clock()
    app = create_app(
        database_url=database_url,
        wrong_keys=WrongKeyLimiter(clock=clock),
        wrong_passwords=WrongKeyLimiter(clock=clock),
        api_keys=KeyCache(fixed=api_key),
    )
    transport = ASGITransport(app=app, client=("172.18.0.5", 40000))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        token = await _sign_in(client, *admin)
        wrong = {"current_password": "not it at all", "new_password": "the next password"}
        for _ in range(10):
            response = await client.put("/api/account/password", json=wrong, headers=_bearer(token))
            assert response.status_code == 401
            assert response.json() == {"detail": "Invalid current password."}
            assert "www-authenticate" not in response.headers
        right = {"current_password": admin[1], "new_password": "the next password"}
        waited = await client.put("/api/account/password", json=right, headers=_bearer(token))
        assert waited.status_code == 429
        # The session itself was never wrong: it still opens every route.
        assert (await client.get("/api/movies", headers=_bearer(token))).status_code == 200
        clock.now += 61
        done = await client.put("/api/account/password", json=right, headers=_bearer(token))
        assert done.status_code == 200
