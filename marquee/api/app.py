"""The HTTP API: the app factory and the server ``marquee api`` runs.

The lifespan builds the database engine and disposes of it; nothing connects at import time.
At start it reads the API key, storing it first when the database has none
(:mod:`marquee.library.api_access`). ``/health/live`` and ``/health/ready`` need no key.
Everything under ``/api`` needs the API key or a session made with it
(:mod:`marquee.api.auth`), but for signing in and asking whether a credential is needed
(:mod:`marquee.api.routes.auth`); an address that keeps sending a wrong one is slowed. The
interactive documentation and ``/openapi.json`` exist only when ``MARQUEE_ENVIRONMENT`` is
``development``.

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

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee import __version__
from marquee.api.auth import KeyCache, require_credential
from marquee.api.rate_limit import WrongKeyLimiter
from marquee.api.routes import (
    app_settings,
    auth,
    connections,
    deployments,
    engine_settings,
    health,
    jobs,
    library,
    library_folders,
    runs,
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
from marquee.config import settings
from marquee.db import migrate
from marquee.db.engine import create_engine, create_session_factory
from marquee.jobs import queries
from marquee.library import api_access, notifications
from marquee.library import app_settings as app_settings_store
from marquee.logging import set_level

request_log = logging.getLogger("marquee.api.requests")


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
        logging.getLogger(__name__).warning("API | log level not read: %s", type(exc).__name__)
        return
    set_level(level)


async def _store_key(sessions: async_sessionmaker[AsyncSession], keys: KeyCache) -> None:
    """Read the API key, storing it first when there is none. A database that does not
    answer yet is not fatal: the first request that presents a credential tries again."""
    try:
        async with sessions() as session:
            keys.set(await api_access.ensure_key(session))
    except (SQLAlchemyError, OSError, api_access.KeyUnavailableError) as exc:
        logging.getLogger(__name__).warning(
            "API | the API key was not read at start (%s); it is read on first use",
            type(exc).__name__,
        )


def create_app(
    *,
    database_url: str | None = None,
    wrong_keys: WrongKeyLimiter | None = None,
    api_keys: KeyCache | None = None,
    background: bool = False,
    manage_logging: bool | None = None,
) -> FastAPI:
    """The API, on ``database_url`` or the configured database.

    ``wrong_keys`` counts requests with a missing or wrong key; each app has its own.
    ``api_keys`` holds the API key once read; a test may give one that never reads.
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

    development = settings.MARQUEE_ENVIRONMENT == "development"
    app = FastAPI(
        title="Marquee",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if development else None,
    )
    app.state.wrong_keys = wrong_keys if wrong_keys is not None else WrongKeyLimiter()
    app.state.api_keys = api_keys if api_keys is not None else KeyCache()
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
        errors = [
            {key: value for key, value in error.items() if key not in {"input", "ctx", "url"}}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

    app.include_router(health.router)
    # Signing in needs no credential yet; its routes require one where they need it.
    app.include_router(auth.router, prefix="/api")
    api = APIRouter(prefix="/api", dependencies=[Depends(require_credential)])
    api.include_router(library.router)
    api.include_router(jobs.router)
    api.include_router(runs.router)
    api.include_router(deployments.router)
    api.include_router(taste.router)
    api.include_router(taste_map.router)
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
    web app's generated types. It needs no database and no key, and it is the same whatever
    ``MARQUEE_ENVIRONMENT`` says (that only decides whether the API serves it)."""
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
    )
