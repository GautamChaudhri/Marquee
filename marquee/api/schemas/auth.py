"""Signing in, the session it makes, and the API key."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from marquee.library.api_access import MAX_PRESENTED


class SessionCreate(BaseModel):
    key: str = Field(min_length=1, max_length=MAX_PRESENTED, description="The API key")


class SessionCreated(BaseModel):
    token: str = Field(
        description="The session token, shown this once. Present it as the API key is "
        "presented: Authorization: Bearer <token> or X-Api-Key: <token>."
    )
    expires_at: datetime


class AuthState(BaseModel):
    required: bool = Field(description="Whether /api needs a credential")
    valid: bool = Field(description="Whether the credential this request presented is valid")


class ApiKeyValue(BaseModel):
    key: str = Field(description="The API key")
