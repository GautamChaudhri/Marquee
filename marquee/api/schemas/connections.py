"""Connections to outside services as the Settings page reads and sends them.

Write-only secrets: a request may carry an API key or token; no answer ever does, in any
field. An answer says only whether one is stored (``key_set``) and its last four
characters (``key_hint``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

ConnectionKind = Literal["radarr", "tmdb", "fanart"]
ConnectionStatus = Literal[
    "not_set", "unchecked", "connected", "unreachable", "key_refused", "error", "key_unreadable"
]
FolderState = Literal["readable", "not_readable", "not_mapped"]
TestStatus = Literal["connected", "unreachable", "key_refused", "error"]


class ConnectionFolder(BaseModel):
    path: str = Field(description="The root folder as Radarr reports it; never a local path")
    state: FolderState


class ConnectionEntry(BaseModel):
    id: int | None = Field(description="Null for a kind with nothing stored (status not_set)")
    kind: ConnectionKind
    name: str
    address: str | None = Field(description="Radarr's address; null for TMDB")
    key_set: bool
    key_hint: str | None = Field(description="The secret's last four characters, if any")
    personal_key_set: bool = Field(
        default=False, description="fanart.tv only: whether a personal key is stored"
    )
    personal_key_hint: str | None = Field(
        default=None, description="fanart.tv only: the personal key's last four characters"
    )
    status: ConnectionStatus = Field(
        description="The last check's outcome; not_set with nothing stored, unchecked before "
        "the first check, key_unreadable when the stored secret cannot be decrypted"
    )
    detail: str | None = Field(description="Why a check failed, in words; never a secret")
    checked_at: datetime | None
    app_version: str | None = Field(description="What the service reported at the last check")
    folders: list[ConnectionFolder] | None = Field(
        description="Radarr only: its root folders at the last check, with their state here"
    )
    env_ignored: bool = Field(
        description="The environment still holds this kind's starting values, which are no "
        "longer read (never the values)"
    )
    verify_tls: bool = Field(
        default=True,
        description="Radarr only: whether its certificate is checked (false only for an "
        "https address with Certificate validation off)",
    )


class ConnectionList(BaseModel):
    items: list[ConnectionEntry]


class ConnectionTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ConnectionKind
    address: str | None = Field(default=None, description="Radarr only")
    api_key: str | None = Field(
        default=None,
        description="The key or token to test; omitted, with an id, the stored one is used",
    )
    personal_key: str | None = Field(
        default=None,
        description="fanart.tv only: its personal key; omitted keeps the stored one, empty "
        "tests without one",
    )
    verify_tls: StrictBool | None = Field(
        default=None,
        description="Radarr at an https address only: false accepts any certificate; "
        "omitted keeps the stored value (on for a new connection)",
    )
    id: int | None = Field(default=None, description="The stored connection being edited")


class ConnectionSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ConnectionKind
    name: str | None = Field(default=None, description="The owner's label")
    address: str | None = Field(default=None, description="Radarr only")
    api_key: str | None = Field(
        default=None, description="Needed for a new connection; omitted on an update, kept"
    )
    personal_key: str | None = Field(
        default=None,
        description="fanart.tv only: its optional personal key; omitted keeps the stored one, "
        "empty removes it",
    )
    verify_tls: StrictBool | None = Field(
        default=None,
        description="Radarr at an https address only: false accepts any certificate; "
        "omitted keeps the stored value (on for a new connection)",
    )


class ConnectionTestResult(BaseModel):
    status: TestStatus
    detail: str | None
    app_version: str | None
    folders: list[ConnectionFolder] | None


class ConnectionRefused(BaseModel):
    detail: str = Field(description="Why the save was refused, in words")
    outcome: ConnectionTestResult
