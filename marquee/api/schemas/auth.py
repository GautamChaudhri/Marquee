"""Signing in, the session it makes, the account, first-run setup, and the API key."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from marquee.library.account import PASSWORD_MAX, USERNAME_MAX

# Room for spaces a browser keeps around a username; the account trims them.
_USERNAME_FIELD_MAX = USERNAME_MAX + 64
_PASSWORD_FIELD_MAX = PASSWORD_MAX * 4


class SessionCreate(BaseModel):
    username: str = Field(min_length=1, max_length=_USERNAME_FIELD_MAX)
    password: str = Field(min_length=1, max_length=_PASSWORD_FIELD_MAX)


class SessionCreated(BaseModel):
    token: str = Field(
        description="The session token, shown this once. Present it as the API key is "
        "presented: Authorization: Bearer <token> or X-Api-Key: <token>."
    )
    expires_at: datetime


class AuthState(BaseModel):
    required: bool = Field(description="Whether /api needs a credential")
    valid: bool = Field(description="Whether the credential this request presented is valid")
    account_exists: bool = Field(description="Whether the administrator account exists")
    setup_complete: bool = Field(description="Whether first-run setup is finished")


class AccountCreate(BaseModel):
    username: str = Field(min_length=1, max_length=_USERNAME_FIELD_MAX)
    password: str = Field(min_length=1, max_length=_PASSWORD_FIELD_MAX)


class AccountRename(BaseModel):
    username: str = Field(min_length=1, max_length=_USERNAME_FIELD_MAX)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=_PASSWORD_FIELD_MAX)
    new_password: str = Field(min_length=1, max_length=_PASSWORD_FIELD_MAX)


class AccountInfo(BaseModel):
    username: str
    password_changed_at: datetime


class PasswordChanged(BaseModel):
    signed_out: int = Field(description="Sessions signed out: every one but the caller's")


class SetupCheck(BaseModel):
    name: str
    state: Literal["passed", "warning", "failed"]
    line: str = Field(description="One line for the page")
    blocking: bool = Field(description="Whether setup waits for this check to pass")


class SetupChecks(BaseModel):
    checks: list[SetupCheck]
    ready: bool = Field(description="Whether every blocking check passed")


class SetupState(BaseModel):
    complete: bool
    completed_at: datetime | None
    missing: list[Literal["account", "radarr", "library_folders", "tmdb"]] = Field(
        description="What setup needs before it can finish"
    )


class ApiKeyValue(BaseModel):
    key: str = Field(description="The API key")
