from __future__ import annotations

import logging

import pytest
from httpx import ASGITransport, AsyncClient

from marquee.api.app import create_app, serve
from marquee.api.auth import ModeCache
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.config import settings


async def test_documentation_only_while_developer_mode_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whatever MARQUEE_ENVIRONMENT says; a database that does not answer reads as off."""
    for environment in ("development", "production"):
        monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", environment)
        for mode, expected in ((ModeCache(fixed=True), 200), (None, 404)):
            app = create_app(
                database_url="postgresql+psycopg://u:p@127.0.0.1:1/x", developer_mode=mode
            )
            transport = ASGITransport(app=app)
            async with (
                app.router.lifespan_context(app),
                AsyncClient(transport=transport, base_url="http://test") as c,
            ):
                assert (await c.get("/openapi.json")).status_code == expected
                assert (await c.get("/docs")).status_code == expected
                assert (await c.get("/redoc")).status_code == 404


async def test_every_api_route_requires_the_key(
    api_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", "development")
    schema = create_app(database_url="postgresql+psycopg://u:p@127.0.0.1:1/x").openapi()
    # 50 requests without a key from one address: a limiter that never slows them, so each
    # route's own answer is seen (the limiter has its own tests in test_auth.py).
    app = create_app(
        database_url="postgresql+psycopg://u:p@127.0.0.1:1/x",
        wrong_keys=WrongKeyLimiter(max_failures=1000),
    )
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as offline_client,
    ):
        await _every_route_answers_401(schema, offline_client)


# Signing in, and asking whether a credential is needed: the only routes under /api that
# answer without one.
OPEN = {("post", "/api/auth/sessions"), ("get", "/api/auth/state")}
# The first steps of setup answer without a credential only while no account exists (and,
# for the account, on a fresh installation): without a database they cannot tell, and say so.
UNTIL_THE_ACCOUNT = {("get", "/api/setup/checks"), ("post", "/api/setup/account")}


async def _every_route_answers_401(schema: dict, offline_client: AsyncClient) -> None:
    api_paths = [path for path in schema["paths"] if path.startswith("/api")]
    # 88 paths and 102 operations: signing in added /api/auth/sessions (POST),
    # /api/auth/sessions/current (DELETE), /api/auth/state, /api/auth/api-key, and
    # /api/auth/api-key/regenerate; the proxy added /api/settings/proxy/test; the processor
    # added /api/settings/processor (GET, PUT); the account and setup added
    # /api/setup/{checks,account,state,complete}, /api/account (GET, PUT), and
    # /api/account/password; the first taste profile added /api/taste/seed/preview and
    # /api/taste/seed (POST); unranked runs added
    # /api/runs/{run_id}/candidates/{candidate_id}/large (POST); jump start added
    # /api/jump-start (GET) and /api/jump-start/{start,stop,finish} (POST).
    assert len(api_paths) == 89
    operations = [(method, path) for path in api_paths for method in schema["paths"][path]]
    assert len(operations) == 103
    assert set(operations) >= OPEN | UNTIL_THE_ACCOUNT
    for method, path in operations:
        if (method, path) in OPEN:
            continue
        if (method, path) in UNTIL_THE_ACCOUNT:
            body = {"username": "owner", "password": "a password"}
            response = await offline_client.request(method.upper(), path, json=body)
            assert response.status_code == 503, (method, path)
            continue
        operation = schema["paths"][path][method]
        assert {name for req in operation["security"] for name in req} == {
            "HTTPBearer",
            "APIKeyHeader",
        }, path
        url = path
        for name in (
            "movie_id",
            "job_id",
            "run_id",
            "candidate_id",
            "deployment_id",
            "event_id",
            "exemplar_id",
            "evaluation_id",
            "profile_id",
        ):
            url = url.replace("{" + name + "}", "1")
        response = await offline_client.request(method.upper(), url)
        assert response.status_code == 401, (method, path)


async def test_requests_are_logged_without_headers_or_query(
    offline_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="marquee.api.requests"):
        await offline_client.get(
            "/api/movies/1",
            params={"q": "secret-query"},
            headers={"X-Api-Key": "a-presented-key-value"},
        )
    (record,) = [r for r in caplog.records if r.name == "marquee.api.requests"]
    line = record.getMessage()
    assert line.startswith("GET /api/movies/1 401 ")
    assert line.endswith(" ms")
    assert "secret-query" not in caplog.text
    assert "a-presented-key-value" not in caplog.text


def test_a_visitors_forwarded_address_is_not_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    # The web server passes X-Forwarded-For on from 127.0.0.1, the address uvicorn trusts by
    # default: a visitor could then choose the address the wrong-key limiter counts.
    import uvicorn

    given: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: given.update(options))
    serve("127.0.0.1", 8000)
    assert given["proxy_headers"] is False
