"""The Settings page's Library folders card: the pairs that apply, Radarr's root folders and
their state here, detection, and the folder picker's listing.

These answers carry local paths on purpose: choosing where the library is on this machine
is what the card is for. They never carry a secret.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

MAX_PAIRS = 50
PATH_MAX = 4096


class LibraryFolderPair(BaseModel):
    radarr: str = Field(
        max_length=PATH_MAX, description="The folder as Radarr sees it (absolute POSIX path)"
    )
    local: str = Field(
        max_length=PATH_MAX, description="The same folder as this process sees it (absolute)"
    )


class LibraryRootFolder(BaseModel):
    radarr: str = Field(description="A root folder Radarr reports, as Radarr sees it")
    local: str | None = Field(description="Its folder here by the pairs that apply; null: none")
    state: Literal["found", "not_set", "not_found", "not_a_folder", "unreadable"]
    movies_total: int = Field(description="Movies with a file under this root folder")
    movies_found: int | None = Field(
        description="Of those, how many have their folder here; null when not counted (no "
        "folder, or the count ran out of time)"
    )
    writable: bool | None = Field(
        description="Whether the worker can write here, from its newest health check; null "
        "when not checked"
    )
    writable_checked_at: datetime | None
    origin: Literal["environment", "page"] | None = Field(
        description="Where its folder here comes from: environment: MOVIE_ROOTS with "
        "RADARR_MOVIE_ROOTS; page: saved on this page; null when it has none"
    )
    environment_local: str | None = Field(
        description="The folder the environment's pairs alone give it; null when they give "
        "none or the environment sets nothing"
    )


class LibraryFolderExample(BaseModel):
    radarr: str = Field(description="A real movie's folder as Radarr sees it")
    local: str | None = Field(description="Its folder here; null when no pair covers it")


class LibraryFoldersInfo(BaseModel):
    source: Literal["environment", "settings", "none"] = Field(
        description="environment: MOVIE_ROOTS sets them and the page saves mappings inside "
        "it on top; settings: saved on this page; none: not set"
    )
    pairs: list[LibraryFolderPair] = Field(description="The pairs that apply")
    movie_roots: list[str] = Field(
        description="MOVIE_ROOTS in the environment, the limit of a mapping's folder here; "
        "empty when the environment does not set them"
    )
    roots: list[LibraryRootFolder] | None = Field(
        description="One per root folder Radarr reports; null when Radarr did not answer"
    )
    radarr_note: str | None = Field(description="Why the root folders are not known")
    unreported: list[LibraryFolderPair] = Field(
        description="Pairs saved on this page that cover no root folder Radarr reports; "
        "never one of the environment's"
    )
    ignored: list[LibraryFolderPair] = Field(
        description="Mappings saved on this page and not used: their folder here is outside "
        "MOVIE_ROOTS"
    )
    example: LibraryFolderExample | None
    in_container: bool = Field(description="True in the Compose stack (production)")


class LibraryFoldersUpdate(BaseModel):
    pairs: list[LibraryFolderPair] = Field(
        max_length=MAX_PAIRS,
        description="Every pair the page saves. While MOVIE_ROOTS is set: the mappings on top "
        "of the environment's pairs, each inside MOVIE_ROOTS",
    )


class LibraryFolderProposal(BaseModel):
    radarr: str
    local: str | None = Field(description="The folder proposed here; null when none was found")


class LibraryFoldersDetected(BaseModel):
    proposals: list[LibraryFolderProposal] = Field(
        description="One per root folder Radarr reports that has no working folder here"
    )
    complete: bool = Field(description="False when the time limit stopped the search early")
    note: str | None = Field(description="Why nothing could be proposed")


class FilesystemChild(BaseModel):
    name: str
    path: str


class FilesystemListing(BaseModel):
    path: str
    parent: str | None = Field(description="The folder above; null at the filesystem root")
    children: list[FilesystemChild] = Field(description="Visible folders only, never files")
    truncated: bool = Field(description="More folders than the answer lists")
    error: Literal["not_absolute", "not_found", "not_a_folder", "permission_denied"] | None
