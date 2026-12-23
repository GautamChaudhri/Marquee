"""First-run setup: the system check, the administrator account, and finishing.

These routes are mounted outside the router that requires a credential, because two of
them must answer before any credential can exist:

- ``GET /api/setup/checks`` needs none while no account exists, and a credential after.
- ``POST /api/setup/account`` needs none on a fresh installation. On one that was set up
  before accounts existed (it holds movies; migration ``0023`` marked it set up), it needs
  the API key or a session, so nobody else on the network can claim it. Once the account
  exists it answers 409, for good.
- ``GET /api/setup/state`` and ``POST /api/setup/complete`` need a credential.

Refused attempts at the account count with the wrong-key limiter.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError

from marquee.api import auth, setup_checks
from marquee.api.auth import Presented
from marquee.api.schemas.auth import (
    AccountCreate,
    SessionCreated,
    SetupCheck,
    SetupChecks,
    SetupState,
)
from marquee.api.sessions import Session
from marquee.library import account, api_access

router = APIRouter(prefix="/setup", tags=["setup"])

ACCOUNT_EXISTS = "Account: Already exists"
KEY_NEEDED = "This installation was set up before accounts existed. Enter the API key."
MISSING_WORDS = {
    "account": "account",
    "radarr": "Radarr connection",
    "library_folders": "library folders",
    "tmdb": "TMDB connection",
}


NO_DATABASE = "Database not responding"


async def _account_exists(session: Session) -> bool:
    """Whether the account exists; 503 when the database does not answer, since then no
    route here can tell whether it may answer without a credential."""
    try:
        found = await account.exists(session)
        await session.commit()
    except (SQLAlchemyError, OSError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NO_DATABASE) from exc
    return found


async def _require_after_account(request: Request, session: Session, value: str | None) -> None:
    """A credential once the account exists (developer mode lets one through without)."""
    if await _account_exists(session):
        await auth.require_access(request, value)


@router.get(
    "/checks",
    responses={401: {"description": "A credential is needed once the account exists"}},
)
async def checks(request: Request, session: Session, value: Presented) -> SetupChecks:
    """The Welcome page's system check: Database, Worker, Model files, Processor, Library
    mount. Looks only; starts nothing."""
    await _require_after_account(request, session, value)
    rows = await setup_checks.run(session, request.app.state.head_revision)
    await session.commit()
    return SetupChecks(
        checks=[
            SetupCheck(name=row.name, state=row.state, line=row.line, blocking=row.blocking)
            for row in rows
        ],
        ready=setup_checks.ready(rows),
    )


@router.post(
    "/account",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "An installation set up before accounts needs the API key"},
        409: {"description": "An account exists already"},
        422: {"description": "A username or password the account refuses"},
        429: {"description": "Too many refused attempts"},
    },
)
async def create_account(
    body: AccountCreate, request: Request, response: Response, session: Session, value: Presented
) -> SessionCreated:
    """Make the administrator account and sign in: the answer is a session, as sign-in's
    is. No credential on a fresh installation; the API key or a session on one set up
    before accounts existed."""
    response.headers["Cache-Control"] = "no-store"
    if await _account_exists(session):
        if (wait := auth.waiting(request)) is not None:
            raise wait
        auth.count_failure(request)
        raise HTTPException(status.HTTP_409_CONFLICT, ACCOUNT_EXISTS)
    if await account.setup_complete(session):
        await session.commit()
        credential = await auth.check(request, value) if value is not None else None
        if credential is None:
            raise auth.refuse(request, KEY_NEEDED)
    await session.commit()
    try:
        await account.create(session, body.username, body.password)
    except account.AccountError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except account.AccountExistsError as exc:
        auth.count_failure(request)
        raise HTTPException(status.HTTP_409_CONFLICT, ACCOUNT_EXISTS) from exc
    token, expires = await api_access.create_session(session)
    return SessionCreated(token=token, expires_at=expires)


async def _state(session: Session) -> SetupState:
    completed = await account.setup_completed_at(session)
    missing = await account.missing_for_setup(session)
    await session.commit()
    return SetupState(complete=completed is not None, completed_at=completed, missing=missing)


@router.get("/state", dependencies=[auth.AccessDependency])
async def setup_state(session: Session) -> SetupState:
    """Whether setup is finished, and which of its four requirements are not met yet: the
    account, a stored Radarr connection, library folders, a stored TMDB connection."""
    return await _state(session)


@router.post(
    "/complete",
    dependencies=[auth.AccessDependency],
    responses={409: {"description": "A requirement is not met"}},
)
async def complete(session: Session) -> SetupState:
    """Finish setup. 409 naming what is missing. Calling it again changes nothing."""
    try:
        await account.complete_setup(session)
    except account.SetupIncompleteError as exc:
        words = ", ".join(MISSING_WORDS[item] for item in exc.missing)
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Missing: {words[0].upper()}{words[1:]}"
        ) from exc
    return await _state(session)
