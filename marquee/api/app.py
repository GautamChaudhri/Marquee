"""The HTTP API: the app factory and the server ``marquee api`` runs.

The lifespan builds the database engine and disposes of it; nothing connects at import time.
At start it reads the API key, storing it first when the database has none
(:mod:`marquee.library.api_access`). ``/health/live`` and ``/health/ready`` need no key.
Everything under ``/api`` needs the API key or a session (:mod:`marquee.api.auth`), but for
signing in with the administrator's username and password, asking whether a credential is
needed (:mod:`marquee.api.routes.auth`), and the first steps of setup
(:mod:`marquee.api.routes.setup`); an address that keeps sending a wrong one is slowed.
While developer mode is on (the Settings page's switch), ``/api`` needs no credential but
from another site, and the interactive documentation (``/docs``) and ``/openapi.json`` are
served, on this server's own address; otherwise both answer 404. ``MARQUEE_ENVIRONMENT``
has no say in either.

Requests are logged as method, path, status, and time taken: never a header, and never a
query string. Uvicorn's own access log, which prints the query string, is off.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee import __version__
from marquee.api import auth as auth_dependency
from marquee.api.auth import DEVELOPER_MODE_ON, KeyCache, ModeCache, require_access
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.api.routes import (
    account,
    app_settings,
    auth,
    connections,
    deployments,
    engine_settings,
    health,
    jobs,
    jump_start,
    library,
    library_folders,
    runs,
    setup,
    system,
    taste,
    taste_map,
    text_profiles,
)
from marquee.api.routes import (
    health_check as health_check_routes,
)
from marquee.api.routes import (
    notifications as notification_routes,
)
from marquee.db import migrate
from marquee.db.engine import create_engine, create_session_factory
from marquee.jobs import queries
from marquee.jobs.handlers.poster_run import NoTasteProfileError
from marquee.jobs.jump_start import RunTypeLockedError
from marquee.library import account as account_store
from marquee.library import api_access, notifications
from marquee.library import app_settings as app_settings_store
from marquee.logging import set_level

logger = logging.getLogger(__name__)
request_log = logging.getLogger("marquee.api.requests")

PASSWORDS_WAITING = "Too many passwords are being checked. Try again shortly."
PASSWORDS_RETRY_S = 3  # about what a full queue of hashes takes


async def _worker_present(session: AsyncSession) -> tuple[bool, int]:
    status = await queries.worker_status(session)
    await session.commit()
    return status.running, status.queued


async def _apply_stored_log_level(sessions: async_sessionmaker[AsyncSession]) -> None:
    try:
        async with sessions() as session:
            level = await app_settings_store.read(session, "log_level")
            await session.commit()
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("API | log level not read: %s", type(exc).__name__)
        return
    set_level(level)


async def _store_key(sessions: async_sessionmaker[AsyncSession], keys: KeyCache) -> None:
    """Read the API key, storing it first when there is none. A database that does not
    answer yet is not fatal: the first request that presents a credential tries again."""
    try:
        async with sessions() as session:
            keys.set(await api_access.ensure_key(session))
    except (SQLAlchemyError, OSError, api_access.KeyUnavailableError) as exc:
        logger.warning(
            "API | the API key was not read at start (%s); it is read on first use",
            type(exc).__name__,
        )


def create_app(
    *,
    database_url: str | None = None,
    wrong_keys: WrongKeyLimiter | None = None,
    wrong_passwords: WrongKeyLimiter | None = None,
    api_keys: KeyCache | None = None,
    developer_mode: ModeCache | None = None,
    background: bool = False,
    manage_logging: bool | None = None,
) -> FastAPI:
    """The API, on ``database_url`` or the configured database.

    ``wrong_keys`` counts requests with a missing or wrong key; each app has its own.
    ``wrong_passwords`` counts wrong passwords only: while it makes an address wait, no
    password from it is checked.
    ``api_keys`` holds the API key once read, ``developer_mode`` whether that mode is on;
    a test may give either one that never reads. ``/docs`` and ``/openapi.json`` are served
    only while developer mode is on, decided per request.
    ``manage_logging`` (default: as ``background``, so the served API) sets the process's
    log level to the Settings page's at start and whenever a save changes it.
    """
    manage_logging = background if manage_logging is None else manage_logging

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(database_url)
        app.state.engine = engine
        app.state.sessions = create_session_factory(engine)
        app.state.head_revision = migrate.head_revision()
        if api_keys is None:
            await _store_key(app.state.sessions, app.state.api_keys)
        if manage_logging:
            await _apply_stored_log_level(app.state.sessions)
        if await app.state.developer_mode.current(app.state.sessions):
            logger.warning(DEVELOPER_MODE_ON)
        # The served API sends notifications too, and watches the worker: a stopped worker
        # cannot say so itself.
        tasks = (
            [
                asyncio.create_task(notifications.sender_loop(app.state.sessions)),
                asyncio.create_task(notifications.worker_loop(app.state.sessions, _worker_present)),
            ]
            if background
            else []
        )
        try:
            yield
        finally:
            await notifications.stop_tasks(tasks)
            await engine.dispose()

    app = FastAPI(
        title="Marquee",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.wrong_keys = wrong_keys if wrong_keys is not None else WrongKeyLimiter()
    app.state.wrong_passwords = (
        wrong_passwords if wrong_passwords is not None else WrongKeyLimiter()
    )
    app.state.api_keys = api_keys if api_keys is not None else KeyCache()
    app.state.developer_mode = developer_mode if developer_mode is not None else ModeCache()
    app.state.manage_logging = manage_logging

    @app.middleware("http")
    async def log_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            request_log.info(
                "%s %s %d %.1f ms",
                request.method,
                request.url.path,
                status_code,
                (time.perf_counter() - started) * 1000,
            )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default answer repeats what was sent ("input"), and a body may hold a
        # key or token (the connection routes). Say where and why, never what.
        # A model's own refusal reads as it was written, without pydantic's lead-in.
        errors = [
            {
                key: value.removeprefix("Value error, ") if key == "msg" else value
                for key, value in error.items()
                if key not in {"input", "ctx", "url"}
            }
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    @app.exception_handler(account_store.BusyError)
    async def too_many_passwords_waiting(_request: Request, _exc: Exception) -> JSONResponse:
        # No password was checked, so neither limiter counts it.
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": PASSWORDS_WAITING},
            headers={"Retry-After": str(PASSWORDS_RETRY_S)},
        )

    @app.exception_handler(NoTasteProfileError)
    async def no_taste_profile(_request: Request, exc: Exception) -> JSONResponse:
        # The code lets the page offer to build one, whichever route refused.
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(exc), "code": "no_taste_profile"},
        )

    @app.exception_handler(RunTypeLockedError)
    async def run_type_locked(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(exc), "code": "jump_start_active"},
        )

    @app.get("/openapi.json", include_in_schema=False)
    async def openapi_json(request: Request) -> JSONResponse:
        if not await auth_dependency.developer_mode(request):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
        return JSONResponse(app.openapi())

    @app.get("/docs", include_in_schema=False)
    async def docs(request: Request) -> HTMLResponse:
        if not await auth_dependency.developer_mode(request):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
        return get_swagger_ui_html(openapi_url="/openapi.json", title="Marquee API")

    app.include_router(health.router)
    # Signing in and first-run setup need no credential yet; their routes require one
    # where they need it.
    app.include_router(auth.router, prefix="/api")
    app.include_router(setup.router, prefix="/api")
    api = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
    api.include_router(account.router)
    api.include_router(library.router)
    api.include_router(jobs.router)
    api.include_router(runs.router)
    api.include_router(deployments.router)
    api.include_router(taste.router)
    api.include_router(taste_map.router)
    api.include_router(jump_start.router)
    api.include_router(system.router)
    api.include_router(connections.router)
    api.include_router(library_folders.router)
    api.include_router(app_settings.router)
    api.include_router(engine_settings.router)
    api.include_router(text_profiles.router)
    api.include_router(notification_routes.router)
    api.include_router(health_check_routes.router)
    app.include_router(api)
    return app


def openapi_document() -> str:
    """The API's OpenAPI document as JSON text, as ``marquee api-schema`` writes it for the
    web app's generated types. It needs no database and no key, and it is the same whether
    or not developer mode is on (that only decides whether the API serves it)."""
    return json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n"


def serve(host: str, port: int) -> None:
    """Run the API under uvicorn until interrupted."""
    import uvicorn

    uvicorn.run(
        create_app(background=True),
        host=host,
        port=port,
        # Marquee's own logging is already set up; uvicorn's access log would print query
        # strings, so the request middleware above logs instead.
        log_config=None,
        access_log=False,
        server_header=False,
        # The web server passes a visitor's own headers on, and in the container it connects
        # from 127.0.0.1, which uvicorn trusts by default: a made-up X-Forwarded-For would then
        # choose the address the limiters count.
        proxy_headers=False,
    )
