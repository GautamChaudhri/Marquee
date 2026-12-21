"""The administrator account on the Settings page: its username, and changing its password.

Needs a credential, like every other route. A wrong current password is 401 and counts
as a wrong key and a wrong password (:func:`marquee.api.auth.wrong_password`); it carries no
``WWW-Authenticate``, because the request's own credential was fine.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from marquee.api import auth
from marquee.api.auth import Access
from marquee.api.schemas.auth import AccountInfo, AccountRename, PasswordChange, PasswordChanged
from marquee.api.sessions import Session
from marquee.library import account

router = APIRouter(prefix="/account", tags=["auth"])

NO_ACCOUNT = "No account exists."
WRONG_PASSWORD = "Invalid current password."


def _info(view: account.AccountView) -> AccountInfo:
    return AccountInfo(username=view.username, password_changed_at=view.password_changed_at)


@router.get("", responses={404: {"description": "No account exists"}})
async def get_account(session: Session) -> AccountInfo:
    """The username and when the password last changed."""
    view = await account.get(session)
    await session.commit()
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_ACCOUNT)
    return _info(view)


@router.put(
    "",
    responses={
        404: {"description": "No account exists"},
        422: {"description": "A username the account refuses"},
    },
)
async def rename_account(body: AccountRename, session: Session) -> AccountInfo:
    """Give the account another username. Sessions stay signed in."""
    try:
        view = await account.rename(session, body.username)
    except account.AccountError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except account.NoAccountError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_ACCOUNT) from exc
    return _info(view)


@router.put(
    "/password",
    responses={
        401: {"description": "Wrong current password"},
        404: {"description": "No account exists"},
        422: {"description": "A password the account refuses"},
        429: {"description": "Too many wrong attempts"},
    },
)
async def change_password(
    body: PasswordChange, request: Request, session: Session, caller: Access
) -> PasswordChanged:
    """Change the password, given the current one. Every session but the caller's is
    signed out. While the address must wait after wrong passwords, the current password is
    not checked."""
    if (wait := auth.password_wait(request)) is not None:
        raise wait
    try:
        signed_out = await account.change_password(
            session, body.current_password, body.new_password, keep=caller.token_sha256
        )
    except account.WrongPasswordError as exc:
        raise auth.wrong_password(request, WRONG_PASSWORD) from exc
    except account.AccountError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except account.NoAccountError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_ACCOUNT) from exc
    return PasswordChanged(signed_out=signed_out)
