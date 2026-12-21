"""Signing in and out, and the API key.

``POST /api/auth/sessions`` and ``GET /api/auth/state`` need no credential: one takes the
administrator's username and password in its body, the other says whether a credential is
needed, whether the one presented is valid, whether the account exists, and whether
first-run setup is finished, and nothing else. The other three need one, like every other
route. The API key no longer signs in: it is for scripts that send it in a header.

``GET /api/auth/api-key`` and ``POST /api/auth/api-key/regenerate`` are the only answers in
the API that carry a secret. Both are sent with ``Cache-Control: no-store``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError

from marquee.api import auth
from marquee.api.auth import Caller, Presented
from marquee.api.schemas.auth import ApiKeyValue, AuthState, SessionCreate, SessionCreated
from marquee.api.sessions import Session
from marquee.library import account, api_access

router = APIRouter(prefix="/auth", tags=["auth"])

_WRONG_KEY = {401: {"description": "Wrong key"}, 429: {"description": "Too many wrong keys"}}
_SIGN_IN = {
    401: {"description": "Wrong username or password"},
    409: {"description": "No account exists yet"},
    429: {"description": "Too many wrong attempts"},
}
WRONG_SIGN_IN = "Invalid username or password."
NO_ACCOUNT = "No account exists. Finish setup first."
NO_DATABASE = "the database does not answer"
_NO_STORE = "no-store"


@router.post("/sessions", status_code=status.HTTP_201_CREATED, responses=_SIGN_IN)
async def create_session(body: SessionCreate, request: Request, session: Session) -> SessionCreated:
    """Sign in: a new session for the administrator's username and password. The token is
    shown this once; only its SHA-256 is kept. A wrong pair is 401 and counts as a wrong
    key and as a wrong password. While an address must wait after wrong passwords, no
    password from it is checked, not even the right one, so the wait slows guessing; wrong
    keys alone never stop a sign-in. 409 while no account exists."""
    if (wait := auth.password_wait(request)) is not None:
        raise wait
    if not await account.exists(session):
        await session.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, NO_ACCOUNT)
    if not await account.verify(session, body.username, body.password):
        raise auth.wrong_password(request, WRONG_SIGN_IN)
    token, expires = await api_access.create_session(session)
    return SessionCreated(token=token, expires_at=expires)


@router.delete(
    "/sessions/current",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth.require_credential)],
)
async def end_session(session: Session, value: Presented) -> Response:
    """Sign out the session this request presented. Presenting the key ends nothing."""
    if value is not None:
        await api_access.end_session(session, value)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/state",
    responses={
        429: {"description": "Too many wrong keys"},
        503: {"description": "The database does not answer"},
    },
)
async def state(request: Request, value: Presented) -> AuthState:
    """Whether a credential is needed (not while developer mode is on), whether the one
    presented is valid, whether the administrator account exists, and whether first-run
    setup is finished. A wrong credential counts as a wrong key, so this is no faster a way
    to try keys than any other route; in developer mode it is not counted. 503 while the
    database does not answer: the web server cannot tell which page to send."""
    required = not await auth.developer_mode(request)
    valid = False
    if value is not None:
        valid = await auth.check(request, value) is not None
        if not valid and required:
            refusal = auth.refuse(request)
            if refusal.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
                raise refusal
    try:
        async with request.app.state.sessions() as session:
            exists = await account.exists(session)
            complete = await account.setup_complete(session)
            await session.commit()
    except (SQLAlchemyError, OSError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NO_DATABASE) from exc
    return AuthState(required=required, valid=valid, account_exists=exists, setup_complete=complete)


@router.get("/api-key")
async def api_key(caller: Caller, request: Request, response: Response) -> ApiKeyValue:
    """The API key. One of the two answers in the API that carry a secret."""
    response.headers["Cache-Control"] = _NO_STORE
    key = await request.app.state.api_keys.current(request.app.state.sessions)
    return ApiKeyValue(key=key)


@router.post("/api-key/regenerate")
async def regenerate_api_key(
    caller: Caller, request: Request, response: Response, session: Session
) -> ApiKeyValue:
    """A new API key, shown this once; the old one stops working at once. Every session but
    the caller's is signed out. One of the two answers in the API that carry a secret."""
    response.headers["Cache-Control"] = _NO_STORE
    key = await api_access.regenerate(session, keep=caller.token_sha256)
    request.app.state.api_keys.set(key)
    return ApiKeyValue(key=key)
