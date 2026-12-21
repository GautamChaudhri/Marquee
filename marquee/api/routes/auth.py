"""Signing in and out, and the API key.

``POST /api/auth/sessions`` and ``GET /api/auth/state`` need no credential: one takes the
key in its body, the other says whether a credential is needed and whether the one
presented is valid, and nothing else. The other three need one, like every other route.

``GET /api/auth/api-key`` and ``POST /api/auth/api-key/regenerate`` are the only answers in
the API that carry a secret. Both are sent with ``Cache-Control: no-store``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from marquee.api import auth
from marquee.api.auth import Caller, Presented
from marquee.api.schemas.auth import ApiKeyValue, AuthState, SessionCreate, SessionCreated
from marquee.api.sessions import Session
from marquee.library import api_access

router = APIRouter(prefix="/auth", tags=["auth"])

_WRONG_KEY = {401: {"description": "Wrong key"}, 429: {"description": "Too many wrong keys"}}
_NO_STORE = "no-store"


@router.post("/sessions", status_code=status.HTTP_201_CREATED, responses=_WRONG_KEY)
async def create_session(body: SessionCreate, request: Request, session: Session) -> SessionCreated:
    """Sign in: a new session for the API key in the body. The token is shown this once; only
    its SHA-256 is kept. A wrong key is 401 and counts as a wrong key; the right key is never
    slowed."""
    key = await request.app.state.api_keys.current(request.app.state.sessions)
    if not api_access.key_matches(body.key, key):
        raise auth.refuse(request, "invalid API key")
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


@router.get("/state", responses={429: {"description": "Too many wrong keys"}})
async def state(request: Request, value: Presented) -> AuthState:
    """Whether a credential is needed (not while developer mode is on), and whether the one
    presented is valid. A wrong one counts as a wrong key, so this is no faster a way to try
    keys than any other route; in developer mode it is not counted."""
    required = not await auth.developer_mode(request)
    valid = False
    if value is not None:
        valid = await auth.check(request, value) is not None
        if not valid and required:
            refusal = auth.refuse(request)
            if refusal.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
                raise refusal
    return AuthState(required=required, valid=valid)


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
